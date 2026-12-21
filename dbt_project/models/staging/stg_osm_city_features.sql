select
    location_id,
    city,
    cast(osm_node_id as bigint) as osm_node_id,
    osm_name,
    osm_name_en,
    cast(osm_lat as double) as osm_lat,
    cast(osm_lon as double) as osm_lon,
    cast(nearby_nodes_5km as bigint) as nearby_nodes_5km,
    cast(nearby_nodes_10km as bigint) as nearby_nodes_10km,
    cast(osm_snapshot_elements_total as bigint) as osm_snapshot_elements_total,
    cast(osm_snapshot_size_bytes as bigint) as osm_snapshot_size_bytes
from read_parquet('{{ var("silver_dir") }}/osm_city_features.parquet')
