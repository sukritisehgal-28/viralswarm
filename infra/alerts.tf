# ---------- Alerts: three rules, all sent to the same places ----------
#
# The listener notices problems by itself (src/viralswarm/alerts.py) and writes one line to the log. Two things it can't
# report: that it has died, and that the warehouse has a problem. Those are watched from outside.

variable "alert_email" {
  description = "Where alerts go. Set it in infra/terraform.tfvars, which git ignores. Empty means they only show in the console."
  type        = string
  default     = ""
}
variable "alert_channels" {
  description = "More places, such as Slack: connect it in the Cloud console under Alerting, then list the channel's full name here."
  type        = list(string)
  default     = []
}

resource "google_monitoring_notification_channel" "email" {
  count        = var.alert_email == "" ? 0 : 1
  display_name = "Swarm alerts"
  type         = "email"
  labels       = { email_address = var.alert_email }
  depends_on   = [time_sleep.apis_ready]
}

locals { channels = concat(google_monitoring_notification_channel.email[*].id, var.alert_channels) }

resource "google_monitoring_alert_policy" "needs_you" {
  display_name          = "Swarm: needs you"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.channels
  conditions {
    display_name = "The listener reported something"
    condition_matched_log {
      filter           = "resource.type=\"cloud_run_worker_pool\" AND resource.labels.worker_pool_name=\"swarm-listener\" AND jsonPayload.alert>0"
      label_extractors = { what = "EXTRACT(jsonPayload.message)" } # each different message is told separately
    }
  }
  alert_strategy {
    notification_rate_limit { period = "300s" }
    auto_close = "1800s"
  }
  documentation {
    subject   = "Swarm: needs you"
    mime_type = "text/markdown"
    content   = "$${log.extracted_label.what}\n\nSee everything that is open with `scripts/cloud.sh alerts`."
  }
  depends_on = [time_sleep.apis_ready]
}

# The listener scores stories every five minutes. If that stops, the process is dead or stuck.
resource "google_logging_metric" "scored" {
  name   = "swarm-scored"
  filter = "resource.type=\"cloud_run_worker_pool\" AND resource.labels.worker_pool_name=\"swarm-listener\" AND textPayload:\"listener scored\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
  depends_on = [time_sleep.apis_ready]
}

# A new metric can't be used in a rule straight away.
resource "time_sleep" "metric_ready" {
  create_duration = "30s"
  depends_on      = [google_logging_metric.scored]
}

resource "google_monitoring_alert_policy" "silent" {
  display_name          = "Swarm: the listener has stopped"
  combiner              = "OR"
  severity              = "CRITICAL"
  notification_channels = local.channels
  conditions {
    display_name = "No scoring for 20 minutes"
    condition_absent {
      filter   = "resource.type=\"cloud_run_worker_pool\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.scored.name}\""
      duration = "900s" # counting is in blocks of five minutes, so it fires about 20 minutes after the last one
      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM" # one series for all versions, so a normal deploy is not a silence
      }
    }
  }
  documentation {
    subject = "Swarm: the listener has stopped"
    content = "Nothing has been scored for 20 minutes, so nothing may be recorded. Look at the worker pool `swarm-listener` in Cloud Run. It picks up where it stopped, and reports what it could not recover."
  }
  depends_on = [time_sleep.metric_ready]
}

resource "google_monitoring_alert_policy" "warehouse" {
  display_name          = "Swarm: the warehouse has a problem"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.channels
  conditions {
    display_name = "BigQuery refused an event"
    condition_threshold {
      filter          = "resource.type=\"pubsub_subscription\" AND resource.labels.subscription_id=\"${google_pubsub_subscription.refused.name}\" AND metric.type=\"pubsub.googleapis.com/subscription/num_undelivered_messages\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }
  conditions {
    display_name = "The daily run or the HubSpot sync failed"
    condition_threshold {
      filter          = "resource.type=\"cloud_run_job\" AND resource.labels.job_name=one_of(\"swarm-warehouse\", \"swarm-crm\") AND metric.type=\"run.googleapis.com/job/completed_execution_count\" AND metric.labels.result=\"failed\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
  documentation {
    subject = "Swarm: the warehouse has a problem"
    content = "Either BigQuery refused an event (it waits in the subscription `swarm-events-refused`, with the reason) or a test failed in the daily dbt run (see the job `swarm-warehouse`), or HubSpot could not be updated (see the job `swarm-crm`)."
  }
  depends_on = [time_sleep.apis_ready]
}
