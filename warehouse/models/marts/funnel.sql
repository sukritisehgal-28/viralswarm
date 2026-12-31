-- How many leads reach each step, and how long that takes. Live leads and replays of past cases are never mixed.
-- A lead that reached a step counts for every step before it too, so the numbers can only go down.
with steps as (
  select
    if(live, 'live', 'replay') as leads_from,
    step.*,
    max(if(step.reached, step.step_no, 0)) over (partition by lead_id) as furthest
  from {{ ref('leads') }},
    unnest([
      struct(1 as step_no, 'Lead opened' as step, true as reached, 0.0 as hours),
      (2, 'A brand fits', brands_that_fit > 0, null),
      (3, 'You approved the message', message_approved, null),
      (4, 'Message sent', message_sent, hours_to_send),
      (5, 'Creator joined', joined, hours_to_join),
      (6, 'Offers opened', offers_opened, hours_to_offers),
      (7, 'Creator chose', chosen, hours_to_choice),
      (8, 'Signed by both', signed, hours_to_sign)
    ]) as step
),
counted as (
  select leads_from, step_no, step, countif(furthest >= step_no) as leads, round(avg(hours), 1) as average_hours
  from steps
  group by leads_from, step_no, step
)
select
  *,
  round(100 * safe_divide(leads, lag(leads) over (partition by leads_from order by step_no))) as percent_of_step_before,
  round(100 * safe_divide(leads, first_value(leads) over (partition by leads_from order by step_no))) as percent_of_all
from counted
