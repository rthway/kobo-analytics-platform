FROM node:26-alpine AS build
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html tsconfig.json vite.config.ts ./
COPY public ./public
COPY src ./src
RUN npx vite build

FROM nginxinc/nginx-unprivileged:stable-alpine
# The base image can lag behind Alpine security fixes.
USER root
RUN apk upgrade --no-cache
USER 101
COPY --from=build /build/dist /usr/share/nginx/html
