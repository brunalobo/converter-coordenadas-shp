"""Converter shapefiles: DMS->decimal, reprojeção para EPSG:4326 e WKT."""

import sys
import re
from pathlib import Path
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

# Preencha com o caminho completo para um shapefile se quiser processar apenas um arquivo
INPUT_SHP = r"C:\Users\bruna.lobo\OneDrive - OceanPact Serviços Marítimos S.A\Documentos\MAREM\Indigenous_Village_Locations"

try:
    import geopandas as gpd
    from shapely.geometry import Point
    from shapely.wkt import dumps as wkt_dumps
    from pyproj import CRS
except Exception as e:
    print("Dependências não encontradas. Instale: geopandas, shapely, pyproj, fiona")
    print(e)
    sys.exit(1)


def dms_to_decimal(coord_str):
    """Converte DMS/GMS para decimal; retorna float ou None."""
    if coord_str is None:
        return None
    s = str(coord_str).strip()
    if re.match(r"^[+-]?\d+(?:[\.,]\d+)?$", s):
        return float(s.replace(',', '.'))

    s_clean = s.replace('°', ' ').replace("'", ' ').replace('"', ' ').replace('d', ' ').replace('m', ' ').replace('s', ' ')
    parts = s_clean.split()
    if not parts:
        return None

    direction = None
    last = parts[-1].upper()
    if last in ('N', 'S', 'E', 'W'):
        direction = last
        parts = parts[:-1]

    try:
        deg = float(parts[0]) if len(parts) > 0 else 0.0
        minu = float(parts[1]) if len(parts) > 1 else 0.0
        sec = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        try:
            return float(re.findall(r"[-\d\.]+", s)[0])
        except Exception:
            return None

    dec = abs(deg) + minu / 60.0 + sec / 3600.0
    if direction in ('S', 'W'):
        dec = -dec
    elif deg < 0:
        dec = -dec

    return dec


def convert_gdf_coords(gdf):
    """Tenta criar geometria a partir de colunas lon/lat (DMS possível)."""
    try:
        if gdf.geometry.notnull().any():
            return gdf
    except Exception:
        pass

    lon_keys = [k for k in gdf.columns if k.lower() in ('lon', 'longitude', 'x')]
    lat_keys = [k for k in gdf.columns if k.lower() in ('lat', 'latitude', 'y')]

    if not lon_keys or not lat_keys:
        return gdf

    lon_k = lon_keys[0]
    lat_k = lat_keys[0]

    def make_point(row):
        lon_raw = row.get(lon_k)
        lat_raw = row.get(lat_k)
        lon = dms_to_decimal(lon_raw)
        lat = dms_to_decimal(lat_raw)
        if lon is None or lat is None:
            return None
        try:
            return Point(lon, lat)
        except Exception:
            return None

    gdf['geometry'] = gdf.apply(make_point, axis=1)
    gdf = gdf.set_geometry('geometry')
    return gdf


def process_shapefile(shp_path: Path, out_dir: Path):
    print(f"Processando: {shp_path}")
    try:
        gdf = gpd.read_file(shp_path)
    except Exception as e:
        print(f"Erro ao ler {shp_path}: {e}")
        return

    if gdf.geometry.is_empty.all() or gdf.geometry.isna().all():
        gdf = convert_gdf_coords(gdf)

    try:
        crs = gdf.crs
    except Exception:
        crs = None

    if crs is None:
        print("Aviso: CRS não encontrado. Supondo EPSG:4326")
        gdf.set_crs(epsg=4326, inplace=True)

    try:
        src_epsg = CRS.from_user_input(gdf.crs).to_epsg()
    except Exception:
        src_epsg = None

    if src_epsg != 4326:
        try:
            gdf = gdf.to_crs(epsg=4326)
            print(f"Reprojetado de {src_epsg} para 4326")
        except Exception as e:
            print(f"Falha ao reprojetar {shp_path}: {e}")
    # criar colunas lat_decimal/long_decimal se houver colunas de coordenadas
    lon_keys = [k for k in gdf.columns if k.lower() in ('lon', 'longitude', 'x', 'long', 'lng')]
    lat_keys = [k for k in gdf.columns if k.lower() in ('lat', 'latitude', 'y')]
    if lon_keys and lat_keys:
        lon_k = lon_keys[0]
        lat_k = lat_keys[0]
        try:
            gdf['long_decimal'] = gdf[lon_k].apply(lambda v: dms_to_decimal(v))
            gdf['lat_decimal'] = gdf[lat_k].apply(lambda v: dms_to_decimal(v))
            # Também criar versões em string com separador de ponto fixo e maior precisão
            gdf['long_decimal_str'] = gdf['long_decimal'].apply(lambda v: (f"{v:.8f}" if v is not None else None))
            gdf['lat_decimal_str'] = gdf['lat_decimal'].apply(lambda v: (f"{v:.8f}" if v is not None else None))
        except Exception:
            # se falhar, não interrompe o fluxo
            pass

    # Não sobrescrever _geom se já existir
    if '_geom' not in gdf.columns:
        try:
            gdf['_geom'] = gdf.geometry.copy()
        except Exception:
            pass

    # criar coluna de texto chamada 'geometry' com WKT a partir de _geom (se existir) ou da geometria ativa
    try:
        # Use higher precision for WKT so viewers show the full coordinate
        geom_source = gdf['_geom'] if '_geom' in gdf.columns else gdf.geometry
        gdf['geometry'] = geom_source.apply(
            lambda geom: wkt_dumps(geom, rounding_precision=12) if geom is not None else None
        )
    except Exception as e:
        print(f"Erro ao gerar WKT: {e}")

    out_name = shp_path.stem + '_convertido'
    out_path = out_dir / (out_name + '.shp')
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        # restaurar geometria real antes de salvar
        if '_geom' in gdf.columns:
            gdf = gdf.set_geometry('_geom')
        gdf.to_file(out_path)
        print(f"Salvo: {out_path}")
    except Exception as e:
        print(f"Erro ao salvar {out_path}: {e}")


def main(folder_path: str = None):
    # if INPUT_SHP defined, process that single shapefile path
    if INPUT_SHP:
        shp_path = Path(INPUT_SHP)
        if not shp_path.exists():
            print(f"Shapefile informado em INPUT_SHP não encontrado: {shp_path}")
            return
        targets = [shp_path]
    else:
        if not folder_path:
            print("Nenhum caminho fornecido. Use argumento de pasta ou preencha INPUT_SHP.")
            return
        folder = Path(folder_path)
        if not folder.exists() or not folder.is_dir():
            print(f"Caminho inválido: {folder}")
            return

        # procurar recursivamente por arquivos que compõem shapefiles
        exts = {'.shp', '.shx', '.dbf', '.prj', '.cpg', '.qpj'}
        found = {}
        for p in folder.rglob('*'):
            if p.is_file() and p.suffix.lower() in exts:
                key = (p.parent.resolve(), p.stem)
                found.setdefault(key, set()).add(p.suffix.lower())

        # considerar apenas stems que possuem .shp
        targets = []
        for (parent, stem), suffixes in found.items():
            shp_file = Path(parent) / (stem + '.shp')
            if shp_file.exists():
                targets.append(shp_file)

        if not targets:
            print("Nenhum shapefile (.shp) encontrado na pasta fornecida.")
            return

    base_out = Path(__file__).parent
    out_dir = base_out

    for shp in targets:
        process_shapefile(shp, out_dir)


if __name__ == '__main__':
    if INPUT_SHP:
        main(None)
    else:
        if len(sys.argv) < 2:
            print('Uso: python script-convert-coordinate.py "caminho/para/pasta"')
            sys.exit(1)
        input_path = sys.argv[1]
        main(input_path)

