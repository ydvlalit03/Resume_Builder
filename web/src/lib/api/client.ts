/**
 * Typed API client. Every path, body and response type comes from `schema.d.ts`, which is
 * generated from the backend's OpenAPI spec (`pnpm gen:api`). Change a Pydantic model and
 * this file's callers stop compiling until they match (HLD §9).
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type ErrorResponse = Schemas["ErrorResponse"];

// Relative base URL: requests go to the Next server, which proxies /api/* to FastAPI.
export const api = createClient<paths>({ baseUrl: "" });

/** A non-2xx response, carrying the backend's RFC 7807 style body when it sent one. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: ErrorResponse | undefined;

  constructor(status: number, body: unknown) {
    const parsed = isErrorResponse(body) ? body : undefined;
    super(parsed?.detail ?? `Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.body = parsed;
  }
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  return typeof value === "object" && value !== null && "status" in value && "detail" in value;
}

type FetchResult = { data?: unknown; error?: unknown; response: Response };

/** Turn openapi-fetch's `{ data, error }` into a value or a thrown `ApiError`, which is
 * what TanStack Query expects from a query or mutation function. */
export async function unwrap<R extends FetchResult>(
  request: Promise<R>,
): Promise<Exclude<R["data"], undefined>> {
  const { data, error, response } = await request;
  if (!response.ok) throw new ApiError(response.status, error);
  return data as Exclude<R["data"], undefined>;
}

/** One line for a toast or an inline error. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.body?.detail ?? error.message;
  if (error instanceof TypeError) return "Cannot reach the server. Is the backend running?";
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
