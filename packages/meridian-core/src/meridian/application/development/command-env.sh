# Each command reads this file first (CLAUDE_ENV_FILE), in sh, bash or zsh. The agent program itself
# does not: its sign-in needs the real home folder.

# macOS: Xcode keeps its caches and settings in the home folder, which the sandbox refuses, and it
# ignores HOME.
if [ -d /System/Library ] && [ -n "${GRADLE_USER_HOME:-}" ] && [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  _r="${GRADLE_USER_HOME%/*}"
  export CFFIXED_USER_HOME="$_r/home"
  # Xcode ignores CLANG_MODULE_CACHE_PATH for the manifest of a package
  export SWIFTPM_MODULECACHE_OVERRIDE="$_r/swift-modules"
  export XCODE_XCCONFIG_FILE="${CLAUDE_ENV_FILE%/*}/sandbox.xcconfig"
  export MERIDIAN_APP_BUILD="$_r/app-build"  # for -derivedDataPath
  unset _r
fi

# Java tools do not read HTTPS_PROXY, and the sandbox gives its proxy a new port and password in each
# session: so this writes them into the run's own Gradle and Maven settings.
if [ -n "${HTTPS_PROXY:-}" ] && [ -n "${GRADLE_USER_HOME:-}" ]; then
  _p=${HTTPS_PROXY#*://}; _p=${_p%/}; _hp=${_p##*@}; _h=${_hp%:*}; _o=${_hp##*:}; _u=; _w=
  case $_p in *@*) _c=${_p%@*}; _u=${_c%%:*}; _w=${_c#*:} ;; esac
  mkdir -p "$GRADLE_USER_HOME"
  {
    for _s in http https; do
      printf 'systemProp.%s.proxyHost=%s\nsystemProp.%s.proxyPort=%s\n' $_s "$_h" $_s "$_o"
      printf 'systemProp.%s.proxyUser=%s\nsystemProp.%s.proxyPassword=%s\n' $_s "$_u" $_s "$_w"
    done
    # Java refuses Basic proxy auth for HTTPS by default
    printf 'systemProp.jdk.http.auth.tunneling.disabledSchemes=\n'
    printf 'systemProp.jdk.http.auth.proxying.disabledSchemes=\n'
    # the Kotlin daemon writes in the home folder, which the sandbox refuses
    printf 'kotlin.compiler.execution.strategy=in-process\n'
  } > "$GRADLE_USER_HOME/gradle.properties.new"
  # a build that runs in the background must never read a half-written file
  mv -f "$GRADLE_USER_HOME/gradle.properties.new" "$GRADLE_USER_HOME/gradle.properties"
  _m="${GRADLE_USER_HOME%/*}/m2-settings.xml"
  {
    printf '<settings><proxies>'
    for _s in http https; do
      printf '<proxy><id>%s</id><active>true</active><protocol>%s</protocol>' $_s $_s
      printf '<host>%s</host><port>%s</port><username>%s</username><password>%s</password></proxy>' \
        "$_h" "$_o" "$_u" "$_w"
    done
    printf '</proxies></settings>\n'
  } > "$_m.new"
  mv -f "$_m.new" "$_m"
  # Maven 3.9 gets a 407 from the proxy when it downloads two files at one time
  export MAVEN_ARGS="-s $_m -Daether.connector.basic.threads=1"
  # on macOS Java ignores TMPDIR, and the sandbox refuses the folder that it takes: without this no
  # Java program can make a temporary file (JUnit's @TempDir, the Kotlin compiler)
  _t="${GRADLE_USER_HOME%/*}/tmp"
  mkdir -p "$_t"
  export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }\"-Djava.io.tmpdir=$_t\""
  # Java also reads CFFIXED_USER_HOME, but its tools need the real home (the Maven wrapper)
  [ -z "${CFFIXED_USER_HOME:-}" ] || JAVA_TOOL_OPTIONS="$JAVA_TOOL_OPTIONS \"-Duser.home=$HOME\""
  unset _p _hp _h _o _u _w _c _s _m _t
fi
