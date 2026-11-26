/** Query keys and query/mutation functions, one place per resource. */
import { api, unwrap, type Schemas } from "./client";
import type { paths } from "./schema";

export const queryKeys = {
  resumes: ["resumes"] as const,
  resume: (id: string) => ["resumes", id] as const,
  templates: ["templates"] as const,
  timeToExport: ["metrics", "time-to-export"] as const,
  applications: ["applications"] as const,
  responseRates: ["metrics", "applications"] as const,
  application: (id: string) => ["applications", id] as const,
  jobs: ["jobs"] as const,
  jobList: (params: JobListParams) => ["jobs", "list", params] as const,
};

export type JobListParams = NonNullable<paths["/api/v1/jobs"]["get"]["parameters"]["query"]>;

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

export function listApplications() {
  return unwrap(api.GET("/api/v1/applications"));
}

export function getApplication(id: string) {
  return unwrap(
    api.GET("/api/v1/applications/{application_id}", {
      params: { path: { application_id: id } },
    }),
  );
}

export function createApplication(body: Schemas["ApplicationCreate"]) {
  return unwrap(api.POST("/api/v1/applications", { body }));
}

export function updateApplication(id: string, body: Schemas["ApplicationUpdate"]) {
  return unwrap(
    api.PATCH("/api/v1/applications/{application_id}", {
      params: { path: { application_id: id } },
      body,
    }),
  );
}

export function deleteApplication(id: string) {
  return unwrap(
    api.DELETE("/api/v1/applications/{application_id}", {
      params: { path: { application_id: id } },
    }),
  );
}

export function getResponseRates() {
  return unwrap(api.GET("/api/v1/metrics/applications"));
}

export function matchResume(body: Schemas["MatchRequest"]) {
  return unwrap(api.POST("/api/v1/match", { body }));
}

export function tailorResume(body: Schemas["TailorRequest"]) {
  return unwrap(api.POST("/api/v1/tailor", { body }));
}

export function applyTailor(proposalId: string, body: Schemas["ApplyRequest"]) {
  return unwrap(
    api.POST("/api/v1/tailor/{proposal_id}/apply", {
      params: { path: { proposal_id: proposalId } },
      body,
    }),
  );
}

export function listJobs(query: JobListParams) {
  return unwrap(api.GET("/api/v1/jobs", { params: { query } }));
}

export function getJob(id: string) {
  return unwrap(api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: id } } }));
}

export function refreshJobs() {
  return unwrap(api.POST("/api/v1/jobs/refresh"));
}
