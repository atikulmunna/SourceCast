# SourceCast Demo Access

SourceCast is hosted on AWS EC2 for on-demand demos.

To keep operating costs low, the demo intentionally does not use an Elastic IP.
That means a raw `sslip.io` URL can change whenever the EC2 instance is stopped
and restarted. If an older demo link does not load, the app is not necessarily
broken; the public IP may simply have rotated.

SourceCast is currently invite-only. Request access at
[source-cast.vercel.app](https://source-cast.vercel.app), which opens a GitHub
issue, for:

- the current demo URL
- demo account credentials
- a short walkthrough of the source ingestion and cited-answer workflow

This setup keeps the project affordable while still allowing the full MVP to run
when a demo is needed.

## The access page

[source-cast.vercel.app](https://source-cast.vercel.app) is a static page in
`deploy/vercel` (HTML and CSS, no build step, no scripts), so it stays up while
EC2 is stopped.

The Vercel project `source-cast` is connected to this repository with its Root
Directory set to `deploy/vercel`. A push to `main` that changes that folder
publishes it; other branches get a preview deployment. `ignoreCommand` in
`vercel.json` skips any push that does not change the folder since the last
successful deployment, and builds whenever that cannot be told.

Do not run `vercel deploy` from `deploy/vercel`: with the Root Directory set,
the CLI looks for `deploy/vercel/deploy/vercel` and fails. Deploying from the
repository root would upload the whole working tree, local `.env` files
included. Redeploy from the Vercel dashboard if a push is not enough.

Everything committed in `deploy/vercel` is served publicly. `.vercelignore`
keeps `.env*` and other dotfiles out. Its patterns match by name because a Git
deployment applies them from the repository root: a path pattern such as `/*`
removed the whole repository once, and Vercel still reported the empty
deployment as Ready, so check the live page after a change to that file.
