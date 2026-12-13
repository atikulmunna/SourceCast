# SourceCast on AWS EC2

This deployment runs SourceCast on one always-on EC2 instance:

- Caddy reverse proxy on ports `80` and `443`
- Next.js frontend
- FastAPI backend
- ARQ background worker
- External managed Neon Postgres, Upstash Redis, Qdrant Cloud, and OpenRouter

The frontend and backend share one origin. Browser calls use `/api/v1/...`, and
Caddy routes `/api/*` to FastAPI.

## Recommended Instance

Start with `t4g.small` in a low-cost region such as `us-east-1`:

- 2 vCPU
- 2 GiB RAM
- Enough for the hosted MVP because model calls and vector storage are
  offloaded to OpenRouter and Qdrant Cloud.

Use Ubuntu 24.04 ARM64. Allocate 10 GB gp3 EBS for the portfolio demo path.
This is enough for the Dockerized MVP, but leaves limited headroom for build
cache and temporary audio files. Run Docker cleanup periodically if disk usage
gets high.

## Security Group

Allow inbound:

| Port | Source | Purpose |
|---|---|---|
| `22` | Your IP only | SSH |
| `80` | `0.0.0.0/0` | HTTP / Let's Encrypt |
| `443` | `0.0.0.0/0` | HTTPS |

Do not expose backend port `8000` or frontend port `3000` publicly.

## Instance Metadata

The server fetches URLs that users add, so the instance metadata service is
locked down: IMDSv2 only, with a hop limit of 1 so the containers cannot reach
it. Nothing in SourceCast uses it (there is no instance role).
`provision-ec2.ps1` launches new instances this way. For an existing instance
(it can be stopped or running):

```sh
aws ec2 modify-instance-metadata-options --region us-east-1 \
  --instance-id i-0ce4d03572b49ee4f \
  --http-endpoint enabled --http-tokens required --http-put-response-hop-limit 1
aws ec2 describe-instances --region us-east-1 --instance-ids i-0ce4d03572b49ee4f \
  --query "Reservations[0].Instances[0].MetadataOptions"
```

The second command should show `HttpTokens: required` and
`HttpPutResponseHopLimit: 1`.

## Bootstrap

Copy `bootstrap-ec2.sh` into EC2 user data when launching the instance, or run it
manually as root:

```bash
sudo bash bootstrap-ec2.sh
```

It installs Docker, clones the repo into `/opt/sourcecast`, and creates:

```text
/opt/sourcecast/deploy/aws/.env
```

If you want AWS CLI to create the EC2 instance, security group, and key pair,
run this locally from PowerShell:

```powershell
.\deploy\aws\provision-ec2.ps1 -Region us-east-1 -InstanceType t4g.small
```

By default, SSH is restricted to your current public IP and HTTP/HTTPS are open.
The script saves a generated private key under `deploy/aws/*.pem`, which is
ignored by git.

## Configure Secrets

SSH into the instance and edit:

```bash
sudo nano /opt/sourcecast/deploy/aws/.env
```

For first boot by public IP:

```env
SOURCECAST_SITE_ADDRESS=:80
FRONTEND_URL=http://YOUR_EC2_PUBLIC_IP
NEXT_PUBLIC_API_URL=
```

After pointing a domain to the EC2 public IP:

```env
SOURCECAST_SITE_ADDRESS=sourcecast.example.com
FRONTEND_URL=https://sourcecast.example.com
NEXT_PUBLIC_API_URL=
```

Keep `NEXT_PUBLIC_API_URL` empty for AWS. That makes the frontend call the API on
the same origin through Caddy.

The managed services go in the same file. The backend refuses to start in
production without `OPENROUTER_API_KEY`:

```env
DATABASE_URL=<Neon pooled URL, pasted as Neon prints it>
DIRECT_URL=<Neon direct URL>
REDIS_URL=rediss://default:<password>@<host>.upstash.io:6379
QDRANT_URL=https://<cluster>.cloud.qdrant.io
QDRANT_API_KEY=<Qdrant key>
OPENROUTER_API_KEY=<a key used only by this server>
```

See the [Environment Guide](../../docs/DEPLOYMENT_ENV.md) for every setting.

## Start

For on-demand demos, use the start helper. It starts EC2, prints the current
`sslip.io` URL, updates the remote app origin, and health-checks the deployment:

```powershell
.\deploy\aws\start-sourcecast.ps1
```

Stop the instance when the demo is over:

```powershell
.\deploy\aws\stop-sourcecast.ps1
```

Without an Elastic IP, AWS can assign a new public IP on every stop/start. Use
the URL printed by `start-sourcecast.ps1`. Public README links should point to
`docs/DEMO_ACCESS_REQUEST.md` rather than a raw `sslip.io` URL, because old
rotating-IP links cannot display an app-level notification after AWS releases
that address.

For manual startup on the instance:

```bash
cd /opt/sourcecast/deploy/aws
docker compose up -d --build
```

Apply migrations from the backend container:

```bash
docker compose exec backend python -m alembic upgrade head
```

Check health:

```bash
docker compose ps
curl http://localhost/health
```

Validate the compose file without real secrets:

```bash
SOURCECAST_ENV_FILE=./.env.example docker compose --env-file .env.example config
```

## Deploy Updates

```bash
cd /opt/sourcecast
git pull --ff-only
cd deploy/aws
docker compose up -d --build
docker compose exec backend python -m alembic upgrade head
```

## Logs

```bash
docker compose logs -f backend
docker compose logs -f worker
docker compose logs -f frontend
docker compose logs -f caddy
```

Each container keeps at most three 10 MB log files (`x-logging` in
`docker-compose.yml`), so logs cannot fill the disk; older lines are dropped.
The rotation applies to containers created after the change, so run
`docker compose up -d --force-recreate` once after pulling it.

## Cost Guardrails

- Use one EC2 instance only for the MVP.
- Keep Neon, Upstash, and Qdrant on their existing plans.
- Set an AWS Budget alert below your project cap, for example `$25` and `$40`.
- Stop or terminate the EC2 instance when you no longer need the always-on demo.

Create a `$40/year` AWS Budget alert from PowerShell:

```powershell
.\deploy\aws\create-budget.ps1 -LimitUsd 40 -TimeUnit ANNUALLY -AlertEmail you@example.com
```

AWS sends a confirmation email before budget notifications activate.
