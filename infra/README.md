# Deploying gp on the box

doco-cd deploys `compose.yml` from main (`.doco-cd.box.yml`). Beside the old stack, gp joins its network and uses
its Postgres (database `gp`) and vLLM. One-time host setup, as root:

1. Database: `docker exec -i gpai-postgres-1 psql -U postgres -c "CREATE ROLE gp LOGIN PASSWORD '<pw>'" -c "CREATE DATABASE gp OWNER gp"`
2. `/etc/gp/gp.toml` (mode 640), from `infra/gp.toml.example`; `/etc/gp/secrets/github_token` (mode 600): a token
   that may push to AyAggarwal/gp, for the lab worker's landings.
3. doco-cd polls this repository too: add it to `/etc/gpai/doco-cd/poll.yaml` with `target: box`.
4. Caddy routes the new site to `gp-app:8000` (gp's app on the shared network).
5. Entra: add the new site's address as a redirect URI on the UI's app registration.
