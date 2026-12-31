terraform {
  required_version = ">= 1.9"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 7.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
    time   = { source = "hashicorp/time", version = "~> 0.12" }
  }
}

variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "image" {
  description = "Empty on the first pass, which only creates the base. scripts/deploy.sh fills it in."
  type        = string
  default     = ""
}
variable "claude_ready" {
  description = "True once a Claude key has been stored with scripts/key.sh. Live leads need both keys."
  type        = bool
  default     = false
}
variable "gemini_ready" {
  description = "True once a Gemini key has been stored with scripts/key.sh. Live leads need both keys."
  type        = bool
  default     = false
}
variable "hubspot_ready" {
  description = "True once a HubSpot key has been stored with scripts/key.sh. Until then, nothing goes to HubSpot."
  type        = bool
  default     = false
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  db_socket = "/cloudsql/${google_sql_database_instance.db.connection_name}"
  live      = var.image == "" ? 0 : 1
  crm       = local.live == 1 && var.hubspot_ready ? 1 : 0
  jobs      = "projects/${var.project_id}/locations/${var.region}/jobs"
  # Logins without a password: the container proves who it is with a pass that Google renews every hour.
  limited = { for k, a in { web = google_service_account.web, pages = google_service_account.pages, deal = google_service_account.deal,
  crm = google_service_account.crm } : k => trimsuffix(a.email, ".gserviceaccount.com") }
  limited_url = { for k, login in local.limited :
  k => "postgresql://${urlencode(login)}@/${google_sql_database.swarm.name}?host=${local.db_socket}" }
  env = {
    DATABASE_URL = google_secret_manager_secret.s["database-url"].secret_id
    AUTHOR_SALT  = google_secret_manager_secret.s["author-salt"].secret_id
  }
  # Only the pipeline gets these, and only once they exist: a job can't start with an empty secret.
  model_keys = merge(
    var.claude_ready ? { ANTHROPIC_API_KEY = google_secret_manager_secret.s["anthropic-key"].secret_id } : {},
    var.gemini_ready ? { GEMINI_API_KEY = google_secret_manager_secret.s["gemini-key"].secret_id } : {},
  )
}

resource "google_project_service" "api" {
  for_each = toset([
    "run.googleapis.com", "sqladmin.googleapis.com", "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com", "secretmanager.googleapis.com", "iam.googleapis.com", "bigquery.googleapis.com",
    "pubsub.googleapis.com", "cloudscheduler.googleapis.com", "monitoring.googleapis.com", "logging.googleapis.com",
  ])
  service            = each.key
  disable_on_destroy = false
}

# A service that was just switched on can refuse calls for a short while.
resource "time_sleep" "apis_ready" {
  create_duration = "60s"
  triggers        = { services = join(" ", keys(google_project_service.api)) }
  depends_on      = [google_project_service.api]
}

# ---------- Who may do what ----------

resource "google_service_account" "app" {
  account_id   = "swarm-app"
  display_name = "Swarm listener and pipeline"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_service_account" "builder" {
  account_id   = "swarm-builder"
  display_name = "Builds the swarm image"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "app_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.app.member
}

# Lets the backfill command read the public GDELT dataset. It can run queries, not read other private data.
resource "google_project_iam_member" "app_bigquery" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = google_service_account.app.member
}

# The dashboard has its own identity. It can read a few tables, and holds no secret.
resource "google_service_account" "web" {
  account_id   = "swarm-web"
  display_name = "Swarm dashboard"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "web_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.web.member
}

# The container that opens strangers' web pages. It holds no secret and may start nothing.
resource "google_service_account" "pages" {
  account_id   = "swarm-pages"
  display_name = "Swarm page reader"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "pages_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.pages.member
}

# The private page for creators and brands. It holds no secret, and its database login can call two functions and read no table.
resource "google_service_account" "deal" {
  account_id   = "swarm-deal"
  display_name = "Swarm deal page"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "deal_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.deal.member
}

# The container that talks to HubSpot. It is the only one with that key, and its login can read one list of changes.
resource "google_service_account" "crm" {
  account_id   = "swarm-crm"
  display_name = "Swarm HubSpot sync"
  depends_on   = [time_sleep.apis_ready]
}

resource "google_project_iam_member" "crm_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.crm.member
}

resource "google_project_iam_member" "limited_login" {
  for_each = {
    web   = google_service_account.web.member
    pages = google_service_account.pages.member
    deal  = google_service_account.deal.member
    crm   = google_service_account.crm.member
  }
  project = var.project_id
  role    = "roles/cloudsql.instanceUser"
  member  = each.value
}

# The listener may start the pipeline and the HubSpot sync, and the pipeline may start page readers. Nothing else can be started.
resource "google_cloud_run_v2_job_iam_member" "app_starts" {
  for_each = local.live == 0 ? {} : merge({ pipeline = google_cloud_run_v2_job.pipeline[0].name, pages = google_cloud_run_v2_job.pages[0].name },
  local.crm == 1 ? { crm = google_cloud_run_v2_job.crm[0].name } : {})
  name     = each.value
  location = var.region
  role     = "roles/run.jobsExecutorWithOverrides"
  member   = google_service_account.app.member
}

resource "google_project_iam_member" "builder" {
  project = var.project_id
  role    = "roles/cloudbuild.builds.builder"
  member  = google_service_account.builder.member
}

# ---------- Image storage ----------

resource "google_artifact_registry_repository" "repo" {
  repository_id = "swarm"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [time_sleep.apis_ready]
}

# ---------- Postgres: smallest size, no backups, reachable only through Google's connector ----------

resource "google_sql_database_instance" "db" {
  name                = "swarm-db"
  region              = var.region
  database_version    = "POSTGRES_17"
  deletion_protection = false
  settings {
    tier                        = "db-f1-micro"
    edition                     = "ENTERPRISE"
    disk_size                   = 10
    disk_autoresize_limit       = 20
    deletion_protection_enabled = false
    backup_configuration { enabled = false }
    database_flags {
      name  = "cloudsql.iam_authentication"
      value = "on"
    }
    ip_configuration {
      ipv4_enabled = true # no authorized networks are listed, so direct connections are refused
      ssl_mode     = "ENCRYPTED_ONLY"
    }
  }
  depends_on = [time_sleep.apis_ready]
}

resource "google_sql_database" "swarm" {
  name            = "swarm"
  instance        = google_sql_database_instance.db.name
  deletion_policy = "ABANDON" # removed together with the instance
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "salt" {
  length  = 48
  special = false
}

resource "google_sql_user" "swarm" {
  name            = "swarm"
  instance        = google_sql_database_instance.db.name
  password        = random_password.db.result
  deletion_policy = "ABANDON"
}

# These start with no rights at all. The listener adds each to its small group (migrations 003, 005 and 007).
resource "google_sql_user" "limited" {
  for_each        = local.limited
  name            = each.value
  instance        = google_sql_database_instance.db.name
  type            = "CLOUD_IAM_SERVICE_ACCOUNT"
  deletion_policy = "ABANDON"
}

# ---------- Secrets ----------

resource "google_secret_manager_secret" "s" {
  for_each  = toset(["database-url", "author-salt", "anthropic-key", "gemini-key", "hubspot-key"]) # you fill in the last three
  secret_id = "swarm-${each.key}"
  replication {
    auto {}
  }
  depends_on = [time_sleep.apis_ready]
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.s["database-url"].id
  secret_data = "postgresql://${google_sql_user.swarm.name}:${random_password.db.result}@/${google_sql_database.swarm.name}?host=${local.db_socket}"
}

resource "google_secret_manager_secret_version" "author_salt" {
  secret      = google_secret_manager_secret.s["author-salt"].id
  secret_data = random_password.salt.result
}

resource "google_secret_manager_secret_iam_member" "crm" {
  secret_id = google_secret_manager_secret.s["hubspot-key"].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.crm.member
}

resource "google_secret_manager_secret_iam_member" "app" {
  for_each  = { for k, v in google_secret_manager_secret.s : k => v if k != "hubspot-key" }
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.app.member
}

# ---------- The always-on listener ----------

resource "google_cloud_run_v2_worker_pool" "listener" {
  count               = local.live
  name                = "swarm-listener"
  location            = var.region
  deletion_protection = false
  scaling { manual_instance_count = 1 }
  template {
    service_account = google_service_account.app.email
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
    }
    containers {
      image = var.image
      args  = ["swarm", "listen"]
      resources { limits = { cpu = "1", memory = "512Mi" } }
      dynamic "env" {
        for_each = local.env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = "latest"
            }
          }
        }
      }
      dynamic "env" {
        for_each = {
          CLAUDE_READY    = var.claude_ready
          GEMINI_READY    = var.gemini_ready
          PIPELINE_JOB    = "${local.jobs}/swarm"
          EVENTS_TOPIC    = google_pubsub_topic.events.id
          DASHBOARD_LOGIN = google_sql_user.limited["web"].name
          FETCHER_LOGIN   = google_sql_user.limited["pages"].name
          DEAL_LOGIN      = google_sql_user.limited["deal"].name
          CRM_LOGIN       = google_sql_user.limited["crm"].name
          CRM_JOB         = local.crm == 1 ? "${local.jobs}/swarm-crm" : ""
        }
        content {
          name  = env.key
          value = env.value
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [
    google_secret_manager_secret_version.database_url, google_secret_manager_secret_version.author_salt,
    google_secret_manager_secret_iam_member.app, google_project_iam_member.app_sql, google_pubsub_topic_iam_member.app_publishes,
  ]
}

# ---------- The pipeline: starts for one command, then disappears ----------

resource "google_cloud_run_v2_job" "pipeline" {
  count               = local.live
  name                = "swarm"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.app.email
      timeout         = "1500s" # one idea can take Gemini a few minutes, and a rewrite as long again
      max_retries     = 0       # a failed command is resumed on purpose, with `resume`
      volumes {
        name = "cloudsql"
        cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
      }
      containers {
        image = var.image
        args  = ["swarm", "status"]
        resources { limits = { cpu = "1", memory = "512Mi" } }
        dynamic "env" {
          for_each = merge(local.env, local.model_keys)
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value
                version = "latest"
              }
            }
          }
        }
        env {
          name  = "PAGES_JOB"
          value = "${local.jobs}/swarm-pages"
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }
  depends_on = [
    google_secret_manager_secret_version.database_url, google_secret_manager_secret_version.author_salt,
    google_secret_manager_secret_iam_member.app, google_project_iam_member.app_sql,
  ]
}

# ---------- The page reader: one container per lead, gone within a minute ----------

resource "google_cloud_run_v2_job" "pages" {
  count               = local.live
  name                = "swarm-pages"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.pages.email
      timeout         = "180s"
      max_retries     = 1
      volumes {
        name = "cloudsql"
        cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
      }
      containers {
        image = var.image
        args  = ["python", "-m", "viralswarm.pages"]
        resources { limits = { cpu = "1", memory = "512Mi" } }
        env {
          name  = "DATABASE_URL"
          value = local.limited_url["pages"]
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }
  depends_on = [google_project_iam_member.pages_sql, google_project_iam_member.limited_login, google_sql_user.limited]
}

# ---------- HubSpot: a short-lived container that starts when a company or a deal has changed ----------

resource "google_cloud_run_v2_job" "crm" {
  count               = local.crm # a job can't start with an empty secret, so it exists only once the key does
  name                = "swarm-crm"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.crm.email
      timeout         = "300s"
      max_retries     = 0 # the listener tries again by itself
      volumes {
        name = "cloudsql"
        cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
      }
      containers {
        image = var.image
        args  = ["swarm", "crm"]
        resources { limits = { cpu = "1", memory = "512Mi" } }
        env {
          name  = "DATABASE_URL"
          value = local.limited_url["crm"]
        }
        env {
          name = "HUBSPOT_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.s["hubspot-key"].secret_id
              version = "latest"
            }
          }
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }
  depends_on = [
    google_project_iam_member.crm_sql, google_project_iam_member.limited_login, google_sql_user.limited,
    google_secret_manager_secret_iam_member.crm,
  ]
}

# ---------- The dashboard: private, and switched off when nobody is looking ----------

resource "google_cloud_run_v2_service" "web" {
  count               = local.live
  name                = "swarm-web"
  location            = var.region
  deletion_protection = false
  template {
    service_account                  = google_service_account.web.email
    timeout                          = "3600s" # how long one live connection may stay open; the page reconnects
    max_instance_request_concurrency = 80
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
    }
    containers {
      image = var.image
      args  = ["swarm", "web", "--host", "0.0.0.0"]
      ports { container_port = 8080 }
      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }
      env {
        name  = "DATABASE_URL"
        value = local.limited_url["web"]
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [google_project_iam_member.web_sql, google_project_iam_member.limited_login, google_sql_user.limited]
}

# ---------- The deal page: private as well, because everything here is a test ----------

resource "google_cloud_run_v2_service" "deal" {
  count               = local.live
  name                = "swarm-deal"
  location            = var.region
  deletion_protection = false
  template {
    service_account                  = google_service_account.deal.email
    timeout                          = "30s"
    max_instance_request_concurrency = 40
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
    }
    containers {
      image = var.image
      args  = ["swarm", "deal-page", "--host", "0.0.0.0"]
      ports { container_port = 8080 }
      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }
      env {
        name  = "DATABASE_URL"
        value = local.limited_url["deal"]
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [google_project_iam_member.deal_sql, google_project_iam_member.limited_login, google_sql_user.limited]
}

output "dashboard" { value = one(google_cloud_run_v2_service.web[*].uri) }
output "image_base" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}/swarm"
}
output "image" { value = var.image }
output "builder" { value = google_service_account.builder.id }
