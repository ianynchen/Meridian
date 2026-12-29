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
                  onChange({ ...values, swift_temp_folder: e.target.checked })
                }
              />
              Let Swift runs write in the temp folder of this account
            </label>
            <p id="swift_temp_folder-help" className="hint">
              Swift cannot build in the sandbox without it. A run gets only the
              places that Swift uses there, but other programs can also keep
              temporary files in them. Only on macOS, and only for a repo with a{" "}
              <code>Package.swift</code> file or an Xcode project.
            </p>
          </div>
        </div>
        <div>
          <span className="row-label">App tests</span>
          <div>
            <label className="switch">
              <input
                type="checkbox"
                checked={values.app_tests_outside_sandbox ?? false}
                aria-describedby="app_tests_outside_sandbox-help"
                onChange={(e) =>
                  onChange({
                    ...values,
                    app_tests_outside_sandbox: e.target.checked,
                  })
                }
              />
              Run the tests of iPhone and Mac apps outside the sandbox
            </label>
            <p id="app_tests_outside_sandbox-help" className="hint">
              A test can then read, change and delete each file of this account,
              also Meridian&apos;s keys, start programs and use the network. Use
              it only for repos you trust. A Mac app test uses the settings and
              data of a copy of the app on this Mac. The switch goes on only
              when no run works, and off at once; then update the check command
              of each app repo. The tests need macOS, an Xcode project and the
              Swift switch above.
            </p>
          </div>
        </div>
        <div>
          <span className="row-label">Services</span>
          <div>
            <label className="switch">
              <input
                type="checkbox"
                checked={values.local_services ?? false}
                aria-describedby="local_services-help"
                onChange={(e) =>
                  onChange({ ...values, local_services: e.target.checked })
                }
              />
              Docker and local services in runs
            </label>
            <p id="local_services-help" className="hint">
              Runs can then use Docker and each program that listens on this
              machine, for example a database. With Docker, an agent can read,
              change and delete each file of this account, also Meridian&apos;s
              keys. Use it only for repos you trust. The switch goes on only
              when no run works. When you switch it off, each next check and
              session runs without it; a coding session that is open keeps it
              until it ends. Only on macOS.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
