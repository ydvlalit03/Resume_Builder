/** Query keys and query/mutation functions, one place per resource. */
import { api, unwrap } from "./client";

export const queryKeys = {
  resumes: ["resumes"] as const,
  resume: (id: string) => ["resumes", id] as const,
  templates: ["templates"] as const,
};

export function listResumes() {
  return unwrap(api.GET("/api/v1/resumes"));
}
