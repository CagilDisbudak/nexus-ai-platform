import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { ARCHIVE_ACCEPT, validateArchive } from "@/features/repositories/labels";
import { type Repository, repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { toastError, toastSuccess } from "@/lib/toast";

/** Sync and delete actions shared by the list and the detail page. */
export function useRepositoryActions(workspaceId: string) {
  const queryClient = useQueryClient();
  const refresh = async (repository: Repository) => {
    await queryClient.invalidateQueries({ queryKey: repositoryKeys.list(workspaceId) });
    await queryClient.invalidateQueries({ queryKey: repositoryKeys.detail(repository.id) });
  };
  const sync = useMutation({
    mutationFn: ({ repository, file }: { repository: Repository; file?: File }) =>
      repositoriesApi.sync(repository.id, file),
    onSuccess: async ({ version }, { repository }) => {
      await refresh(repository);
      toastSuccess(
        "Sync started",
        `Version ${version.number} of ${repository.name} is being indexed.`,
      );
    },
    onError: (error) => toastError(error),
  });
  const remove = useMutation({
    mutationFn: (repository: Repository) => repositoriesApi.remove(repository.id),
    onSuccess: async (_, repository) => {
      await queryClient.invalidateQueries({ queryKey: repositoryKeys.list(workspaceId) });
      queryClient.removeQueries({ queryKey: repositoryKeys.detail(repository.id) });
      toastSuccess("Repository deleted", repository.name);
    },
    onError: (error) => toastError(error),
  });
  return { sync, remove };
}

/** Picks a new archive for an archive repository's sync. */
export function useArchivePicker(onPicked: (file: File) => void) {
  const input = useRef<HTMLInputElement>(null);
  const element = (
    <input
      ref={input}
      type="file"
      accept={ARCHIVE_ACCEPT}
      className="sr-only"
      aria-label="Choose a new archive"
      tabIndex={-1}
      onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (!file) return;
        const problem = validateArchive(file);
        if (problem) toastError(new Error(problem), "This archive cannot be used");
        else onPicked(file);
      }}
    />
  );
  return { element, open: () => input.current?.click() };
}
