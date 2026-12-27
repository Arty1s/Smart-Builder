import { api } from "./api";

export type ContactMessage = {
  id: number;
  name: string | null;
  email: string;
  topic: string;
  message: string;
  status: "new" | "done";
  created_at: string | null;
};

export const listContactMessages = (status?: ContactMessage["status"]) =>
  api.get<{ new_count: number; messages: ContactMessage[] }>(`/admin/contact-messages${status ? `?status=${status}` : ""}`);
export const setContactStatus = (id: number, status: ContactMessage["status"]) =>
  api.patch<ContactMessage>(`/admin/contact-messages/${id}`, { status });
export const createResetLink = (id: number) =>
  api.post<{ link: string; email: string; expires_hours: number }>(`/admin/contact-messages/${id}/reset-link`);
export const deleteContactMessage = (id: number) => api.delete<void>(`/admin/contact-messages/${id}`);
