FROM node:22-alpine AS build
WORKDIR /src/frontend
COPY frontend/package.json .
RUN npm install
COPY frontend/ .
COPY CHANGELOG.md /src/CHANGELOG.md
ARG OSPULSE_BUILD_REVISION
RUN npm run build
FROM nginx:alpine
COPY --from=build /src/frontend/build /usr/share/nginx/html
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
