FROM node:20-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci --legacy-peer-deps || npm install --legacy-peer-deps
# Next's native compiler ships as an optional dependency, and npm skips a
# failed optional download without an error (this broke a deploy). Make sure
# the binary for this platform is present before building.
RUN PKG="@next/swc-linux-$(node -p process.arch)-gnu" \
 && (node -e "require.resolve('$PKG/package.json')" 2>/dev/null \
     || npm install --no-save --legacy-peer-deps "$PKG@$(node -p "require('next/package.json').version")") \
 && node -e "require.resolve('$PKG/package.json')"
COPY . .
# Baked into the client bundle at build time. "/api" (same origin, proxied by
# Caddy) keeps the image independent of the domain it is deployed on.
ARG NEXT_PUBLIC_API_URL=/api
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:20-slim
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=build /app/package*.json ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/.next ./.next
COPY --from=build /app/public ./public
COPY --from=build /app/next.config.mjs ./next.config.mjs
EXPOSE 3000
CMD ["npm", "start"]
