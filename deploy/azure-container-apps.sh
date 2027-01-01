#!/usr/bin/env bash
# Deploy Astra to Azure Container Apps (run on your Mac after `az login`).
set -euo pipefail
RESOURCE_GROUP="${RESOURCE_GROUP:-astra-rg}"
LOCATION="${LOCATION:-centralindia}"
APP_NAME="${APP_NAME:-astra}"
az group create --name "$RESOURCE_GROUP" --location "$LOCATION"
az containerapp up \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --source . \
  --target-port 8000 \
  --ingress external \
  --env-vars OLLAMA_URL="${OLLAMA_URL:-}" CHROMA_PATH=/data/chroma
echo "Deployed. Check the FQDN above, then open https://<fqdn>/health"
