export const env = {
  apiUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
  apiKey: process.env.NEXT_PUBLIC_API_KEY,
} as const;
