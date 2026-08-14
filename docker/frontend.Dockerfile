# Frontend image. Build context is ./frontend (see docker-compose.yml), so
# this Dockerfile only ever sees the Next.js app, never the Python backend.

FROM node:20-slim AS builder

WORKDIR /app

# Dependencies first, from the lockfile alone, so this layer only invalidates
# on a real dependency change.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# This is a client-rendered app -- the browser calls the API directly rather
# than the Next.js server fetching on its behalf -- so NEXT_PUBLIC_* values
# are inlined into the JS bundle at build time and must already be correct
# here. docker-compose.yml passes them as build args.
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ARG NEXT_PUBLIC_API_KEY=
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}
ENV NEXT_PUBLIC_API_KEY=${NEXT_PUBLIC_API_KEY}

RUN npm run build

FROM node:20-slim

WORKDIR /app
ENV NODE_ENV=production

COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/public ./public
COPY --from=builder /app/package.json ./package.json
COPY --from=builder /app/next.config.ts ./next.config.ts

EXPOSE 3000

CMD ["npm", "start"]
