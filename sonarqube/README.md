# SonarQube — always-on local instance

SonarQube Community Build + PostgreSQL, kept running across reboots.

## Start

```bash
cp .env.example .env     # then change POSTGRES_PASSWORD
docker compose up -d
```

First boot takes **2-4 minutes** while Elasticsearch builds its indices. Watch it:

```bash
docker compose logs -f sonarqube
docker compose ps          # waits until STATUS shows (healthy)
```

Then open <http://localhost:9000> — initial login `admin` / `admin`, which it
forces you to change.

## Staying up

`restart: unless-stopped` on both services means they come back after a crash
and after a reboot, and stay down only if you explicitly `docker compose stop`.
That relies on the Docker daemon itself starting at boot:

```bash
systemctl is-enabled docker      # should print: enabled
sudo systemctl enable docker     # if it doesn't
```

## Volumes

Four named volumes hold everything that must survive a container replacement:

| Volume | Mount | Holds |
| --- | --- | --- |
| `sonarqube_data` | `/opt/sonarqube/data` | Elasticsearch indices, embedded config store |
| `sonarqube_extensions` | `/opt/sonarqube/extensions` | installed plugins |
| `sonarqube_logs` | `/opt/sonarqube/logs` | web / compute-engine / ES / access logs |
| `postgresql_data` | `/var/lib/postgresql/data` | **all analysis history and settings** |

`/opt/sonarqube/temp` is deliberately *not* a volume — SonarQube rebuilds it on
every boot and persisting it causes stale-lock startup failures.

`docker compose down` keeps all of them. Only `docker compose down -v` destroys
your history.

## Back up

Everything that matters is in Postgres:

```bash
docker compose exec db pg_dump -U sonar sonarqube | gzip > sonar-$(date +%F).sql.gz
```

Restore:

```bash
gunzip -c sonar-2026-11-27.sql.gz | docker compose exec -T db psql -U sonar sonarqube
```

Do this **before** bumping `SONARQUBE_IMAGE`. A new major migrates the schema on
first boot and there is no downgrade path.

## Scan this repo

Generate a token in SonarQube (My Account → Security → Generate Token), put it
in `.env` as `SONAR_TOKEN`, then:

```bash
docker compose --profile scan run --rm scanner
```

That reads `../sonar-project.properties`. For coverage to show up, generate
`coverage.xml` first:

```bash
cd .. && pytest --cov --cov-report=xml && cd sonarqube
```

## Quality gate (what makes CI fail)

The pipeline's `sonarqube-quality-gate` pipe only *reads* a verdict — the
coverage rule lives here, in SonarQube:

1. **Quality Gates** → create or copy a gate
2. Add condition: `Coverage on New Code` is less than `80%`
3. **Projects** → assign the gate to `sunken-vault`

Without that condition the gate passes regardless of coverage.

## Housekeeping

```bash
docker compose logs -f sonarqube     # follow
docker compose restart sonarqube     # restart just the app
docker compose stop                  # stop; `up -d` brings it back
docker compose pull && docker compose up -d   # upgrade (back up first!)
docker system df -v | grep sonarqube          # volume sizes
```

## Troubleshooting

**Exits immediately with `max virtual memory areas vm.max_map_count [65530] is too low`**

```bash
sudo sysctl -w vm.max_map_count=262144
echo 'vm.max_map_count=262144' | sudo tee /etc/sysctl.d/99-sonarqube.conf
```

**Stuck at `starting`** — give it the full 3 minutes on a cold volume, then
check `docker compose logs sonarqube` for the real error.

**Out of memory during analysis** — raise `SONAR_CE_JAVAOPTS` / 
`SONAR_SEARCH_JAVAOPTS` in `.env`.
