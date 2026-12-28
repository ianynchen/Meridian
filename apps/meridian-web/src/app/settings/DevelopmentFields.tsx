import type { SettingsOut } from "@/lib/settings";

type Values = NonNullable<SettingsOut["development"]>;

/** The section "Development"; nothing when development is not set up in `meridian.toml`. */
export function DevelopmentFields({
  values,
  onChange,
}: {
  values: SettingsOut["development"];
  onChange: (values: Values) => void;
}) {
  if (!values) return null;
  return (
    <section aria-labelledby="development">
      <h2 id="development">Development</h2>
      <div className="rows">
        <div>
          <span className="row-label">Swift</span>
          <div>
            <label className="switch">
              <input
                type="checkbox"
                checked={values.swift_temp_folder}
                aria-describedby="swift_temp_folder-help"
                onChange={(e) =>
                  onChange({ swift_temp_folder: e.target.checked })
                }
              />
              Let Swift runs write in the temp folder of this account
            </label>
            <p id="swift_temp_folder-help" className="hint">
              Swift cannot build in the sandbox without it. A run gets only the
              four places that Swift uses there, but other programs can also
              keep temporary files in them. Only on macOS, and only for a repo
              with a <code>Package.swift</code> file.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
