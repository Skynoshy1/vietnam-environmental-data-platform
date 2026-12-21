with weather_agg as (
    select
        location_id,
        count(*) as day_count,
        sum(hourly_record_count) as hourly_record_count,
        min(weather_date) as start_date,
        max(weather_date) as end_date,
        round(min(temp_min_c), 4) as period_temp_min_c,
        round(max(temp_max_c), 4) as period_temp_max_c,
        round(avg(temp_avg_c), 4) as period_temp_avg_c,
        round(avg(humidity_avg_pct), 4) as period_humidity_avg_pct,
        round(sum(precipitation_sum_mm), 4) as period_precipitation_sum_mm,
        max(requested_model) as requested_model,
        max(provider_confirmed_model) as provider_confirmed_model
    from {{ ref('mart_city_weather_daily') }}
    group by location_id
)

select
    loc.location_id,
    loc.city,
    loc.req_lat,
    loc.req_lon,
    loc.grid_lat,
    loc.grid_lon,
    loc.osm_lat,
    loc.osm_lon,
    loc.distance_req_to_open_meteo_km,
    loc.distance_req_to_osm_city_km,
    loc.distance_open_meteo_to_osm_city_km,
    loc.dq011_status,
    osm.osm_node_id,
    osm.osm_name,
    osm.nearby_nodes_5km,
    osm.nearby_nodes_10km,
    w.day_count,
    w.hourly_record_count,
    w.start_date,
    w.end_date,
    w.period_temp_min_c,
    w.period_temp_max_c,
    w.period_temp_avg_c,
    w.period_humidity_avg_pct,
    w.period_precipitation_sum_mm,
    w.requested_model,
    w.provider_confirmed_model
from {{ ref('stg_locations') }} loc
inner join {{ ref('stg_osm_city_features') }} osm
    on loc.location_id = osm.location_id
inner join weather_agg w
    on loc.location_id = w.location_id
