-- A free trial takes a video as long as Starter's, as the site says since 28 December 2026.
-- Our database received this line by hand that day; applied again, it changes nothing.
update public.plan_definitions set max_video_minutes = 30 where code = 'trial';
