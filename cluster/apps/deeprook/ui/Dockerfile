# ghcr.io/nikghodki/deeprook-ui: Next.js front end (ui/, pnpm) for deeprook.nghodki.ai.
# Build context is this directory (cluster/apps/deeprook/ui). The UI source is staged here by image-spec.sh
# from the deeprook repo (ui/). The browser talks to the API through the front door at the same origin
# (https://deeprook.nghodki.ai), so NEXT_PUBLIC_API_URL is baked at build time to that public URL and Caddy
# routes /api/* to the API service (cluster/platform/edge/caddy/Caddyfile).
# Tag: the version in ui/package.json (image-spec.sh); the commit tag sha-<12>.
FROM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS build
WORKDIR /app
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable && corepack prepare pnpm@9 --activate
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
ARG NEXT_PUBLIC_API_URL=https://deeprook.nghodki.ai
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN pnpm build

FROM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
RUN corepack enable && corepack prepare pnpm@9 --activate
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --prod --frozen-lockfile
COPY --from=build /app/.next ./.next
COPY --from=build /app/public ./public
COPY --from=build /app/next.config.js ./next.config.js
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD node -e "require('http').get('http://127.0.0.1:3000/', r => process.exit(r.statusCode < 400 ? 0 : 1)).on('error', () => process.exit(1))"
CMD ["pnpm", "start", "-p", "3000"]
