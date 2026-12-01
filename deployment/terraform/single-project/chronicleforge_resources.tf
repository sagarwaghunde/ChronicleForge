# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# ChronicleForge domain-specific GCP resources:
# - Firestore persistent campaign state database
# - Vertex AI Search (Discovery Engine) Elderglen lore datastore
# - Secret Manager secret container + least-privilege IAM
# - Cloud DLP & Discovery Engine IAM bindings for the Agent Identity principal

locals {
  chronicleforge_services = [
    "firestore.googleapis.com",
    "dlp.googleapis.com",
    "secretmanager.googleapis.com",
    "discoveryengine.googleapis.com",
  ]
}

resource "google_project_service" "chronicleforge_services" {
  for_each = toset(local.chronicleforge_services)

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false

  depends_on = [google_project_service.bootstrap]
}

# Persistent Campaign State (Characters, Factions, World Events)
resource "google_firestore_database" "campaign_state" {
  project     = var.project_id
  name        = "${var.project_name}-campaign-db"
  location_id = var.region
  type        = "FIRESTORE_NATIVE"

  depends_on = [google_project_service.chronicleforge_services]
}

# Persistent Elderglen Lore Retrieval Store (Vertex AI Search)
resource "google_discovery_engine_data_store" "elderglen_lore" {
  project                     = var.project_id
  location                    = "global"
  data_store_id               = "${var.project_name}-elderglen-lore"
  display_name                = "ChronicleForge Elderglen Lore"
  industry_vertical           = "GENERIC"
  content_config              = "CONTENT_REQUIRED"
  solution_types              = ["SOLUTION_TYPE_SEARCH"]
  create_advanced_site_search = false

  depends_on = [google_project_service.chronicleforge_services]
}

# Secure Secret Manager Container (populate secret version out-of-band; never hardcode)
resource "google_secret_manager_secret" "campaign_webhook_token" {
  project   = var.project_id
  secret_id = "${var.project_name}-webhook-token"

  replication {
    auto {}
  }

  depends_on = [google_project_service.chronicleforge_services]
}

resource "google_secret_manager_secret_iam_member" "agent_webhook_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.campaign_webhook_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
}

resource "google_project_iam_member" "agent_chronicleforge_roles" {
  for_each = toset([
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/discoveryengine.viewer",
  ])

  project = var.project_id
  role    = each.value
  member  = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"

  depends_on = [google_project_service.chronicleforge_services]
}

output "campaign_firestore_database" {
  description = "Firestore database name storing persistent ChronicleForge campaign state."
  value       = google_firestore_database.campaign_state.name
}

output "elderglen_lore_data_store_id" {
  description = "Vertex AI Search data store ID for Elderglen lore retrieval."
  value       = google_discovery_engine_data_store.elderglen_lore.data_store_id
}

output "campaign_webhook_secret_id" {
  description = "Secret Manager secret ID injected into ChronicleForge at runtime."
  value       = google_secret_manager_secret.campaign_webhook_token.secret_id
}
