# ---------- The data warehouse: events go to Pub/Sub, Pub/Sub writes them to BigQuery, and dbt turns them into tables ----------

data "google_project" "this" {}

locals {
  # Google's own identity for Pub/Sub. It does the writing, so no code of ours needs access to the raw table.
  pubsub          = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
  warehouse_image = replace(var.image, "/swarm:", "/warehouse:")
}

resource "google_pubsub_topic" "events" {
  name       = "swarm-events"
  depends_on = [time_sleep.apis_ready]
}

resource "google_pubsub_topic_iam_member" "app_publishes" {
  topic  = google_pubsub_topic.events.id
  role   = "roles/pubsub.publisher"
  member = google_service_account.app.member
}

resource "google_bigquery_dataset" "raw" {
  dataset_id                 = "swarm_raw"
  location                   = var.region
  description                = "Events exactly as they arrived"
  delete_contents_on_destroy = true
  depends_on                 = [time_sleep.apis_ready]
}

resource "google_bigquery_dataset" "tables" {
  dataset_id                 = "swarm"
  location                   = var.region
  description                = "Tables built and tested by dbt"
  delete_contents_on_destroy = true
  depends_on                 = [time_sleep.apis_ready]
}

resource "google_bigquery_table" "events" {
  dataset_id          = google_bigquery_dataset.raw.dataset_id
  table_id            = "events"
  deletion_protection = false
  time_partitioning {
    type  = "DAY"
    field = "publish_time"
  }
  schema = jsonencode([
    { name = "subscription_name", type = "STRING" }, { name = "message_id", type = "STRING" },
    { name = "publish_time", type = "TIMESTAMP" }, { name = "data", type = "JSON" }, { name = "attributes", type = "JSON" },
  ])
}

resource "google_bigquery_dataset_iam_member" "pubsub_writes" {
  dataset_id = google_bigquery_dataset.raw.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = local.pubsub
  depends_on = [google_pubsub_topic.events] # its identity exists once Pub/Sub has been used
}

resource "google_pubsub_subscription" "to_bigquery" {
  name                       = "swarm-events-to-bigquery"
  topic                      = google_pubsub_topic.events.id
  message_retention_duration = "604800s"
  expiration_policy { ttl = "" }
  bigquery_config {
    table          = "${var.project_id}.${google_bigquery_dataset.raw.dataset_id}.${google_bigquery_table.events.table_id}"
    write_metadata = true
  }
  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.refused.id
    max_delivery_attempts = 5
  }
  depends_on = [google_bigquery_dataset_iam_member.pubsub_writes, google_pubsub_topic_iam_member.refused]
}

# An event that BigQuery refuses five times waits here for a week, with the reason, and an alert says so.
resource "google_pubsub_topic" "refused" {
  name       = "swarm-events-refused"
  depends_on = [time_sleep.apis_ready]
}

resource "google_pubsub_subscription" "refused" {
  name                       = "swarm-events-refused"
  topic                      = google_pubsub_topic.refused.id
  message_retention_duration = "604800s"
  expiration_policy { ttl = "" }
}

resource "google_pubsub_topic_iam_member" "refused" {
  topic  = google_pubsub_topic.refused.id
  role   = "roles/pubsub.publisher"
  member = local.pubsub
}

resource "google_pubsub_subscription_iam_member" "hands_over" {
  subscription = google_pubsub_subscription.to_bigquery.id
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub
}

# dbt runs once a day in a container of its own. It can read the raw events and write the tables. It can't reach the
# database, holds no secret and can start nothing.
resource "google_service_account" "warehouse" {
  account_id   = "swarm-warehouse"
  display_name = "Swarm warehouse (dbt)"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "warehouse_queries" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = google_service_account.warehouse.member
}

resource "google_bigquery_dataset_iam_member" "warehouse_reads" {
  dataset_id = google_bigquery_dataset.raw.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = google_service_account.warehouse.member
}

resource "google_bigquery_dataset_iam_member" "warehouse_writes" {
  dataset_id = google_bigquery_dataset.tables.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = google_service_account.warehouse.member
}

resource "google_cloud_run_v2_job" "warehouse" {
  count               = local.live
  name                = "swarm-warehouse"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.warehouse.email
      timeout         = "900s"
      max_retries     = 0
      containers {
        image = local.warehouse_image
        resources { limits = { cpu = "1", memory = "1Gi" } }
        dynamic "env" {
          for_each = { GCP_PROJECT = var.project_id, BQ_LOCATION = var.region }
          content {
            name  = env.key
            value = env.value
          }
        }
      }
    }
  }
}

# The timer may start this one job and nothing else.
resource "google_service_account" "timer" {
  account_id   = "swarm-timer"
  display_name = "Starts the daily warehouse run"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_cloud_run_v2_job_iam_member" "timer_starts" {
  count    = local.live
  name     = google_cloud_run_v2_job.warehouse[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.timer.member
}

resource "google_cloud_scheduler_job" "warehouse" {
  count     = local.live
  name      = "swarm-warehouse-daily"
  region    = var.region
  schedule  = "0 6 * * *"
  time_zone = "Etc/UTC"
  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.warehouse[0].id}:run"
    oauth_token { service_account_email = google_service_account.timer.email }
  }
}
