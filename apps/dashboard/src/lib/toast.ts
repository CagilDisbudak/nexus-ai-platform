import { toast } from "sonner";

import { describeError } from "@/lib/api/errors";

export function toastError(error: unknown, fallbackTitle?: string): void {
  const { title, description } = describeError(error);
  toast.error(fallbackTitle ?? title, { description });
}

export function toastSuccess(title: string, description?: string): void {
  toast.success(title, { description });
}
