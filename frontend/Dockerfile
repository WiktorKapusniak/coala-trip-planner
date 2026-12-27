FROM node:26-slim AS packages
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci

# Development server; docker-compose.yml mounts the code over /srv.
FROM packages AS dev
COPY . .
CMD ["npm", "run", "dev"]

# The finished website, for docker-compose.live.yml.
FROM packages AS live
COPY . .
# Next.js writes the addresses from next.config.ts into the build, so it is needed here already.
ARG BACKEND_URL=http://backend:8000
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build
CMD ["npm", "run", "start"]
