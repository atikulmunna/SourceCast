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
EC2 is stopped. The Vercel project is not connected to the repository, so a
push does not change it. To publish an edit:

```sh
cd deploy/vercel
npx vercel deploy --prod
```

`.vercelignore` uploads only `index.html`, `favicon.ico` and `vercel.json`. Keep
it that way: anything else in the folder, such as the `.env.local` that
`vercel link` writes, would be served publicly.
