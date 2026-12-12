FROM node:22.24.0-alpine3.24

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci && chown -R node:node /app
COPY --chown=node:node index.html tsconfig.json vite.config.ts ./
COPY --chown=node:node src ./src
USER node
EXPOSE 5178
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
