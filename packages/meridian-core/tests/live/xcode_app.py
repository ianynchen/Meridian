"""`APP`: a small app for the iPhone and the Mac with what makes a real build hard in the sandbox: an image,
a package from GitHub with a macro, a script phase, a storyboard, a xib and a developer team."""

import base64
import json
from uuid import UUID

_PROJECT = r"""// !$*UTF8*$!
{
	archiveVersion = 1;
	classes = {};
	objectVersion = 77;
	objects = {
		A00000000000000000000001 = {isa = PBXProject; attributes = {LastUpgradeCheck = 2700; TargetAttributes = {A00000000000000000000020 = {TestTargetID = A00000000000000000000010;};};}; buildConfigurationList = A00000000000000000000030; developmentRegion = en; hasScannedForEncodings = 0; knownRegions = (en, Base); mainGroup = A00000000000000000000002; productRefGroup = A00000000000000000000003; projectDirPath = ""; projectRoot = ""; packageReferences = (A00000000000000000000050); targets = (A00000000000000000000010, A00000000000000000000020);};
		A00000000000000000000002 = {isa = PBXGroup; children = (A00000000000000000000004, A00000000000000000000005, A00000000000000000000003); sourceTree = "<group>";};
		A00000000000000000000003 = {isa = PBXGroup; children = (A00000000000000000000006, A00000000000000000000007); name = Products; sourceTree = "<group>";};
		A00000000000000000000004 = {isa = PBXFileSystemSynchronizedRootGroup; path = Demo; sourceTree = "<group>";};
		A00000000000000000000005 = {isa = PBXFileSystemSynchronizedRootGroup; path = DemoTests; sourceTree = "<group>";};
		A00000000000000000000006 = {isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = Demo.app; sourceTree = BUILT_PRODUCTS_DIR;};
		A00000000000000000000007 = {isa = PBXFileReference; explicitFileType = wrapper.cfbundle; includeInIndex = 0; path = DemoTests.xctest; sourceTree = BUILT_PRODUCTS_DIR;};
		A00000000000000000000010 = {isa = PBXNativeTarget; buildConfigurationList = A00000000000000000000031; buildPhases = (A00000000000000000000011, A00000000000000000000012, A00000000000000000000013, A00000000000000000000014); buildRules = (); dependencies = (); fileSystemSynchronizedGroups = (A00000000000000000000004); packageProductDependencies = (A00000000000000000000051); name = Demo; productName = Demo; productReference = A00000000000000000000006; productType = "com.apple.product-type.application";};
		A00000000000000000000011 = {isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;};
		A00000000000000000000012 = {isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = (A00000000000000000000052); runOnlyForDeploymentPostprocessing = 0;};
		A00000000000000000000020 = {isa = PBXNativeTarget; buildConfigurationList = A00000000000000000000032; buildPhases = (A00000000000000000000021, A00000000000000000000022); buildRules = (); dependencies = (A00000000000000000000023); fileSystemSynchronizedGroups = (A00000000000000000000005); name = DemoTests; productName = DemoTests; productReference = A00000000000000000000007; productType = "com.apple.product-type.bundle.unit-test";};
		A00000000000000000000021 = {isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;};
		A00000000000000000000022 = {isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;};
		A00000000000000000000023 = {isa = PBXTargetDependency; target = A00000000000000000000010; targetProxy = A00000000000000000000024;};
		A00000000000000000000024 = {isa = PBXContainerItemProxy; containerPortal = A00000000000000000000001; proxyType = 1; remoteGlobalIDString = A00000000000000000000010; remoteInfo = Demo;};
		A00000000000000000000030 = {isa = XCConfigurationList; buildConfigurations = (A00000000000000000000040); defaultConfigurationIsVisible = 0; defaultConfigurationName = Debug;};
		A00000000000000000000031 = {isa = XCConfigurationList; buildConfigurations = (A00000000000000000000041); defaultConfigurationIsVisible = 0; defaultConfigurationName = Debug;};
		A00000000000000000000032 = {isa = XCConfigurationList; buildConfigurations = (A00000000000000000000042); defaultConfigurationIsVisible = 0; defaultConfigurationName = Debug;};
		A00000000000000000000040 = {isa = XCBuildConfiguration; name = Debug; buildSettings = {SDKROOT = auto; SUPPORTED_PLATFORMS = "iphoneos iphonesimulator macosx"; SWIFT_VERSION = 5.0; MACOSX_DEPLOYMENT_TARGET = 15.0; IPHONEOS_DEPLOYMENT_TARGET = 18.0; TARGETED_DEVICE_FAMILY = "1,2"; ENABLE_TESTABILITY = YES; ONLY_ACTIVE_ARCH = YES; SWIFT_OPTIMIZATION_LEVEL = "-Onone"; GENERATE_INFOPLIST_FILE = YES; CODE_SIGN_STYLE = Automatic; "CODE_SIGN_IDENTITY[sdk=macosx*]" = "Apple Development"; };};
		A00000000000000000000041 = {isa = XCBuildConfiguration; name = Debug; buildSettings = {PRODUCT_BUNDLE_IDENTIFIER = com.example.demo; DEVELOPMENT_TEAM = ABCDE12345; "EXCLUDED_SOURCE_FILE_NAMES[sdk=macosx*]" = "*.storyboard *.xib"; PRODUCT_NAME = "$(TARGET_NAME)"; };};
		A00000000000000000000042 = {isa = XCBuildConfiguration; name = Debug; buildSettings = {PRODUCT_BUNDLE_IDENTIFIER = com.example.demotests; PRODUCT_NAME = "$(TARGET_NAME)"; BUNDLE_LOADER = "$(TEST_HOST)"; "TEST_HOST[sdk=macosx*]" = "$(BUILT_PRODUCTS_DIR)/Demo.app/Contents/MacOS/Demo"; "TEST_HOST[sdk=iphone*]" = "$(BUILT_PRODUCTS_DIR)/Demo.app/Demo"; };};
		A00000000000000000000013 = {isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;};
		A00000000000000000000014 = {isa = PBXShellScriptBuildPhase; alwaysOutOfDate = 1; buildActionMask = 2147483647; files = (); inputPaths = (); outputPaths = (); runOnlyForDeploymentPostprocessing = 0; shellPath = /bin/sh; shellScript = "echo SCRIPT-RAN";};
		A00000000000000000000050 = {isa = XCRemoteSwiftPackageReference; repositoryURL = "https://github.com/pointfreeco/swift-case-paths.git"; requirement = {kind = upToNextMajorVersion; minimumVersion = 1.5.0;};};
		A00000000000000000000051 = {isa = XCSwiftPackageProductDependency; package = A00000000000000000000050; productName = CasePaths;};
		A00000000000000000000052 = {isa = PBXBuildFile; productRef = A00000000000000000000051;};
	};
	rootObject = A00000000000000000000001;
}
"""
_SCHEME = r"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="2700" version="1.7">
<BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES"><BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES"><BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="A00000000000000000000010" BuildableName="Demo.app" BlueprintName="Demo" ReferencedContainer="container:Demo.xcodeproj"/></BuildActionEntry></BuildActionEntries></BuildAction>
<TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.PosixSpawn" shouldUseLaunchSchemeArgsEnv="YES"><Testables><TestableReference skipped="NO"><BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="A00000000000000000000020" BuildableName="DemoTests.xctest" BlueprintName="DemoTests" ReferencedContainer="container:Demo.xcodeproj"/></TestableReference></Testables></TestAction>
<LaunchAction buildConfiguration="Debug"><BuildableProductRunnable><BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="A00000000000000000000010" BuildableName="Demo.app" BlueprintName="Demo" ReferencedContainer="container:Demo.xcodeproj"/></BuildableProductRunnable></LaunchAction>
</Scheme>
"""
_STORYBOARD = r"""<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" version="3.0" toolsVersion="23000" targetRuntime="iOS.CocoaTouch" propertyAccessControl="none" useAutolayout="YES" launchScreen="YES" useTraitCollections="YES" useSafeAreas="YES" colorMatched="YES" initialViewController="01J-lp-oVM">
<dependencies><plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="23000"/></dependencies>
<scenes><scene sceneID="EHf-IW-A2E"><objects><viewController id="01J-lp-oVM" sceneMemberID="viewController"><view key="view" contentMode="scaleToFill" id="Ze5-6b-2t3"><rect key="frame" x="0.0" y="0.0" width="375" height="667"/><color key="backgroundColor" red="1" green="1" blue="1" alpha="1" colorSpace="custom" customColorSpace="sRGB"/></view></viewController><placeholder placeholderIdentifier="IBFirstResponder" id="iYj-Kq-Ea1" userLabel="First Responder" sceneMemberID="firstResponder"/></objects></scene></scenes>
</document>
"""
_XIB = r"""<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB" version="3.0" toolsVersion="23000" targetRuntime="iOS.CocoaTouch" propertyAccessControl="none" useAutolayout="YES" colorMatched="YES"><dependencies><plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="23000"/></dependencies><objects><placeholder placeholderIdentifier="IBFilesOwner" id="-1" userLabel="File's Owner"/><placeholder placeholderIdentifier="IBFirstResponder" id="-2" customClass="UIResponder"/><view contentMode="scaleToFill" id="iN0-l3-epB"><rect key="frame" x="0.0" y="0.0" width="100" height="100"/></view></objects></document>
"""
_INFO = '"info":{"author":"xcode","version":1}'
_IMAGES = "Demo/Assets.xcassets"
_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEklEQVR4nGP4z8CAFWEXHbQSACj/P8Fu7N9hAAAAAElFTkSuQmCC"

#: As the CI of a repo writes it: `bin/xcodebuild` adds what the sandbox needs.
BUILD = (
    "xcodebuild build-for-testing -project Demo.xcodeproj -scheme Demo"
    " -destination 'generic/platform={}'"
)
IOS = BUILD.format("iOS Simulator")
MAC = BUILD.replace("'generic/platform={}'", "platform=macOS")  # as the prompts and the RUNBOOK
APP: dict[str, str | bytes] = {
    "Demo.xcodeproj/project.pbxproj": _PROJECT,
    "Demo.xcodeproj/xcshareddata/xcschemes/Demo.xcscheme": _SCHEME,
    "Demo/LaunchScreen.storyboard": _STORYBOARD,
    "Demo/Cell.xib": _XIB,
    f"{_IMAGES}/Contents.json": f"{{{_INFO}}}",
    f"{_IMAGES}/Dot.imageset/Contents.json": '{"images":[{"idiom":"universal","filename":"dot.png"}],'
    f"{_INFO}}}",
    f"{_IMAGES}/Dot.imageset/dot.png": base64.b64decode(_PNG),
    "Demo/DemoApp.swift": """import CasePaths
import SwiftUI

@main
struct DemoApp: App {
    var body: some Scene { WindowGroup { Text(greeting("world")) } }
}

func greeting(_ name: String) -> String { "Hello, \\(name)" }

@CasePathable enum Shape { case dot(Int) }
""",
    "DemoTests/DemoTests.swift": """import XCTest
@testable import Demo

final class DemoTests: XCTestCase {
    func testGreeting() { XCTAssertEqual(greeting("x"), "Hello, x") }
}
""",
}

_ORDER = """import Foundation

/// One line of an order: the price of one piece in cents, and the number of pieces.
struct Line {
    let cents: Int
    let count: Int
}
"""


def _small(project: str) -> str:
    for part in (
        "packageReferences = (A00000000000000000000050); ",
        "packageProductDependencies = (A00000000000000000000051); ",
    ):
        assert part in project
        project = project.replace(part, "")
    return "".join(
        line.replace("files = (A00000000000000000000052)", "files = ()")
        for line in project.splitlines(keepends=True)
        if not line.lstrip().startswith(tuple(f"A0000000000000000000005{n} = " for n in "012"))
    )


#: The same app without the package, the storyboard and the xib: it builds in some seconds.
SMALL: dict[str, str] = {
    "Demo.xcodeproj/project.pbxproj": _small(_PROJECT),
    "Demo.xcodeproj/xcshareddata/xcschemes/Demo.xcscheme": _SCHEME,
    "Demo/DemoApp.swift": """import SwiftUI

@main
struct DemoApp: App {
    var body: some Scene { WindowGroup { Text(greeting("world")) } }
}

func greeting(_ name: String) -> String { "Hello, \\(name)" }
""",
    "Demo/Order.swift": _ORDER,
    "DemoTests/DemoTests.swift": """import XCTest
@testable import Demo

final class DemoTests: XCTestCase {
    func testGreeting() { XCTAssertEqual(greeting("x"), "Hello, x") }
}
""",
}


def _changed(path: str, *changes: tuple[str, str]) -> dict[str, str]:
    """`SMALL` with other parts in one file."""
    text = SMALL[path]
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return SMALL | {path: text}


_TEAM = "DEVELOPMENT_TEAM = ABCDE12345;"
#: A Mac app as the template of Xcode makes it: with App Sandbox and the hardened runtime.
BOXED = _changed(
    "Demo.xcodeproj/project.pbxproj",
    (_TEAM, f"{_TEAM} ENABLE_APP_SANDBOX = YES; ENABLE_HARDENED_RUNTIME = YES;"),
) | {
    "DemoTests/DemoTests.swift": """import XCTest
@testable import Demo

final class DemoTests: XCTestCase {
    func testGreetingInTheAppSandbox() {
        XCTAssertNotNil(ProcessInfo.processInfo.environment["APP_SANDBOX_CONTAINER_ID"])
        XCTAssertEqual(greeting("x"), "Hello, x")
    }
}
"""
}
#: The tests have no app: the program `xctest` of Apple runs them.
HOSTLESS = _changed(
    "Demo.xcodeproj/project.pbxproj",
    (' BUNDLE_LOADER = "$(TEST_HOST)";', ""),
    (' "TEST_HOST[sdk=macosx*]" = "$(BUILT_PRODUCTS_DIR)/Demo.app/Contents/MacOS/Demo";', ""),
    (' "TEST_HOST[sdk=iphone*]" = "$(BUILT_PRODUCTS_DIR)/Demo.app/Demo";', ""),
) | {
    "DemoTests/DemoTests.swift": """import XCTest

final class DemoTests: XCTestCase { func testSlow() { sleep(300) } }
"""
}


def _plan(number: int) -> str:
    target = {
        "containerPath": "container:Demo.xcodeproj",
        "identifier": "A00000000000000000000020",
        "name": "DemoTests",
    }
    configuration = {"id": str(UUID(int=number)).upper(), "name": "A", "options": {}}
    plan = {"configurations": [configuration], "defaultOptions": {}, "version": 1}
    return json.dumps(plan | {"testTargets": [{"target": target}]})


_TWO_PLANS = (
    '<TestPlans><TestPlanReference reference="container:Unit.xctestplan" default="YES"/>'
    '<TestPlanReference reference="container:Slow.xctestplan"/></TestPlans>'
)
#: Two test plans in the scheme: a build for testing makes a `.xctestrun` for each.
PLANS = _changed(
    "Demo.xcodeproj/xcshareddata/xcschemes/Demo.xcscheme",
    ("<Testables>", f"{_TWO_PLANS}<Testables>"),
) | {"Unit.xctestplan": _plan(1), "Slow.xctestplan": _plan(2)}
