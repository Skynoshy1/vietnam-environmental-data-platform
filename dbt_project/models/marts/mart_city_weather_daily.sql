{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['location_id', 'weather_date']
    )
}}

with source as (
    select *
    from {{ ref('stg_weather_hourly') }}
    {% if is_incremental() %}
    where weather_date >= (
        select coalesce(max(weather_date), date '1900-01-01') - interval '{{ var("lookback_days", 2) }} days'
        from {{ this }}
    )
    {% endif %}
)

select
    location_id,
    city,
    weather_date,
    count(*) as hourly_record_count,
    round(min(temperature_2m), 4) as temp_min_c,
    round(max(temperature_2m), 4) as temp_max_c,
    round(avg(temperature_2m), 4) as temp_avg_c,
    round(avg(relative_humidity_2m), 4) as humidity_avg_pct,
    round(sum(precipitation), 4) as precipitation_sum_mm,
    round(avg(wind_speed_10m), 4) as wind_speed_avg_kmh,
    round(avg(surface_pressure), 4) as pressure_avg_hpa,
    round(avg(cloud_cover), 4) as cloud_cover_avg_pct,
    round(avg(shortwave_radiation), 4) as shortwave_radiation_avg_wm2,
    max(dq011_status) as dq011_status,
    max(requested_model) as requested_model,
    max(provider_confirmed_model) as provider_confirmed_model
from source
group by location_id, city, weather_date
