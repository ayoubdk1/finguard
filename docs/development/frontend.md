# Frontend Development

The frontend is a **React / TypeScript / Vite** application served by unprivileged Nginx (`nginxinc/nginx-unprivileged:alpine-slim`).

## Checks
- Typecheck: `npx tsc -b --noEmit`
- Lint: `npm run lint`
- Unit tests: `npm test -- --run`
- Audit: `npm audit --audit-level=high`
- E2E: `npm run test:e2e` (Playwright)

Access tokens stay strictly in JavaScript memory (`frontend/src/services/api.ts`), and requests attach W3C `traceparent` headers.
