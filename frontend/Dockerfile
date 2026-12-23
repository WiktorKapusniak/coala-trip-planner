# Development server; docker-compose.yml mounts the code over /srv.
FROM node:26-slim
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
CMD ["npm", "run", "dev"]
