/** Query keys and query/mutation functions, one place per resource. */
import { api, unwrap, type Schemas } from "./client";

export const queryKeys = {
  resumes: ["resumes"] as const,
  resume: (id: string) => ["resumes", id] as const,
  templates: ["templates"] as const,
  timeToExport: ["metrics", "time-to-export"] as const,
};

export function listResumes() {
  return unwrap(api.GET("/api/v1/resumes"));
}

export function getResume(id: string) {
  return unwrap(api.GET("/api/v1/resumes/{resume_id}", { params: { path: { resume_id: id } } }));
}

export function createResume(body: Schemas["ResumeCreateRequest"]) {
  return unwrap(api.POST("/api/v1/resumes", { body }));
}

export function deleteResume(id: string) {
  return unwrap(api.DELETE("/api/v1/resumes/{resume_id}", { params: { path: { resume_id: id } } }));
}

export function listTemplates() {
  return unwrap(api.GET("/api/v1/templates"));
}

export function saveResumeData(id: string, body: Schemas["ResumeDataUpdateRequest"]) {
  return unwrap(
    api.PUT("/api/v1/resumes/{resume_id}/data", { params: { path: { resume_id: id } }, body }),
  );
}

export function updateResumeMeta(id: string, body: Schemas["ResumeMetadataUpdateRequest"]) {
  return unwrap(
    api.PATCH("/api/v1/resumes/{resume_id}", { params: { path: { resume_id: id } }, body }),
  );
}

export function generateBullets(body: Schemas["BulletsRequest"]) {
  return unwrap(api.POST("/api/v1/ai/bullets", { body }));
}

export function transformBullet(body: Schemas["TransformRequest"]) {
  return unwrap(api.POST("/api/v1/ai/bullets/transform", { body }));
}

export function sendBulletEvent(body: Schemas["BulletEventRequest"]) {
  return unwrap(api.POST("/api/v1/ai/events", { body }));
}

export function duplicateResume(id: string, body: Schemas["ResumeDuplicateRequest"]) {
  return unwrap(
    api.POST("/api/v1/resumes/{resume_id}/duplicate", {
      params: { path: { resume_id: id } },
      body,
    }),
  );
}

export function getTimeToExport() {
  return unwrap(api.GET("/api/v1/metrics/time-to-export"));
}

export function shortenBullets(body: Schemas["ShortenRequest"]) {
  return unwrap(api.POST("/api/v1/ai/shorten", { body }));
}
