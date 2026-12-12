---
name: fabric-integration
description: Develop workspace and refresh monitoring features.
---

# Fabric integration

1. Trace app_pages/workspaces.py to src/fabric_client.py. Inspect the specific page for lineage, gateways or refresh operations before assuming a shared client.
2. Check the presence of required configuration without printing values. Distinguish missing dependencies, authorization errors, empty responses and API failures.
3. Mock success, empty and failed responses. Check that cached results respect tenant and workspace boundaries and that switching models updates session state. Use live calls only within the requested scope.
