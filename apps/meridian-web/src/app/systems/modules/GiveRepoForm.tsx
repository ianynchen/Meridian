import Link from "next/link";
import { repoChoices } from "../../../lib/systems";
import { SystemForm } from "../SystemForm";

/** The form of the act Give the repo: a list of the repos, the one named like the planned
 * repo first. */
export function GiveRepoForm({
  name,
  plannedRepo,
  repos,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  name: string;
  plannedRepo: string | null | undefined;
  repos: { id: string; name: string }[];
  busy: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  const options = repoChoices(repos, plannedRepo);
  return (
    <SystemForm
      title={`Give ${name} its repo`}
      fields={[
        {
          name: "repo_id",
          label: "Repo",
          value: options[0]?.value ?? "",
          options,
        },
      ]}
      submit="Give the repo"
      busy={busy || repos.length === 0}
      error={error}
      onSubmit={onSubmit}
      onCancel={onCancel}
    >
      <div>
        <p className="hint">
          No repo for it yet? Add it in the{" "}
          <Link href="/systems/repos">Repos view</Link>, then come back.
        </p>
      </div>
    </SystemForm>
  );
}
