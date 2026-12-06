FROM node:24-bookworm-slim AS build
WORKDIR /app
RUN npm install -g pnpm@11.25.0
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/mobile/package.json apps/mobile/package.json
COPY apps/website/package.json apps/website/package.json
COPY packages/ packages/
RUN pnpm install --frozen-lockfile
COPY apps/ apps/
RUN pnpm build

FROM nginx:1.27-alpine AS mobile
COPY --from=build /app/apps/mobile/.output/public /usr/share/nginx/html
COPY deployment/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80

FROM node:24-bookworm-slim AS website
WORKDIR /app
COPY --from=build --chown=node:node /app/apps/website/.output ./.output
USER node
ENV HOST=0.0.0.0 PORT=3001
EXPOSE 3001
CMD ["node", ".output/server/index.mjs"]
