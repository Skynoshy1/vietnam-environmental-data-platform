select
    location_id,
    city,
    cast(req_lat as double) as req_lat,
    cast(req_lon as double) as req_lon,
    cast(grid_lat as double) as grid_lat,
    cast(grid_lon as double) as grid_lon,
    cast(osm_lat as double) as osm_lat,
    cast(osm_lon as double) as osm_lon,
    cast(distance_req_to_open_meteo_km as double) as distance_req_to_open_meteo_km,
    cast(distance_req_to_osm_city_km as double) as distance_req_to_osm_city_km,
    cast(distance_open_meteo_to_osm_city_km as double) as distance_open_meteo_to_osm_city_km,
    dq011_status
from read_parquet('{{ var("silver_dir") }}/locations.parquet')
