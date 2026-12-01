import java.io.StringReader
import java.util.Properties

plugins {
    id("com.android.application")
}

// Release signing (plan D5). tools/set-signing-password.sh writes these keys into
// local.properties (gitignored); one password serves store and key.
val signingProps = Properties().apply {
    providers.fileContents(rootProject.layout.projectDirectory.file("local.properties"))
        .asText.orNull?.let { load(StringReader(it)) }
}
val signingStore: String? = signingProps.getProperty("dictation.keystore")
val signingAlias: String? = signingProps.getProperty("dictation.keyAlias")
val signingPassword: String? = signingProps.getProperty("dictation.keystorePassword")
val signingProblem: String? = when {
    signingStore.isNullOrBlank() || signingAlias.isNullOrBlank() || signingPassword.isNullOrBlank() ->
        "local.properties lacks dictation.keystore, dictation.keyAlias or dictation.keystorePassword"
    !file(signingStore).isFile -> "keystore not found at $signingStore"
    else -> null
}

val runtimeAarOverride = providers.gradleProperty("nativeRoleProfilerAar").map { file(it) }.orNull
val runtimeAar = runtimeAarOverride ?: file("libs/sherpa-onnx-1.13.8.aar")

android {
    namespace = "ch.og.dictation"
    compileSdk { version = release(36) { minorApiLevel = 1 } }

    defaultConfig {
        applicationId = "ch.og.dictation"
        minSdk = 36
        targetSdk = 36
        versionCode = 12
        versionName = "0.2.5"
        ndk { abiFilters += "arm64-v8a" }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    signingConfigs {
        create("release") {
            if (signingProblem == null) {
                storeFile = file(signingStore!!)
                storePassword = signingPassword
                keyAlias = signingAlias
                keyPassword = signingPassword
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("release")
        }
        // The lab build: its own app beside release (#98), so Android gives it its own storage; debuggable
        // so the phone wrapper can reach its data. The code namespace stays ch.og.dictation.
        create("benchmark") {
            initWith(getByName("release"))
            applicationIdSuffix = ".lab"
            isDebuggable = true
            signingConfig = signingConfigs.getByName("release")
            matchingFallbacks += "release"
        }
    }
    testBuildType = "benchmark"
    testOptions.unitTests.isIncludeAndroidResources = true
    // Model files are read through AssetManager and must stay uncompressed in the APK.
    androidResources { noCompress += listOf("onnx", "txt", "tflite") }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }
}

// Build marker (ADR-029): resolve ABI filters after the DSL is finalized, including init-script
// overrides. The lab app and its instrumentation share their marker.
androidComponents.onVariants { variant ->
    val buildType = requireNotNull(variant.buildType)
    val abis = android.defaultConfig.ndk.abiFilters + android.buildTypes.getByName(buildType).ndk.abiFilters
    val markerTool = rootProject.layout.projectDirectory.file("tools/build_marker.py").asFile.path
    val markerLayout = if (buildType == "release") "owner" else "test"
    val identity = providers.exec {
        commandLine("python3", markerTool, "--native-abis=${abis.sorted().joinToString(",")}")
        runtimeAarOverride?.let { args("--runtime-aar", it.path) }
    }.standardOutput.asText
    val marker = identity.map { "layout=$markerLayout;${it.trim()}" }
    variant.manifestPlaceholders.put("buildMarker", marker)
    variant.hostTests.values.forEach { it.manifestPlaceholders.put("buildMarker", marker) }
    variant.androidTest?.let { test ->
        test.manifestPlaceholders.put("buildMarker", marker)
        // Keep Tensor dispatch in Android's installed native-code directory.
        test.packaging.jniLibs.useLegacyPackaging.set(true)
    }
}

// No third build type: release and the lab build (benchmark) are the only ones.
androidComponents.beforeVariants(androidComponents.selector().withBuildType("debug")) { it.enable = false }
// Release has host tests too: the gate asserts the owner paths and marker on the release variant.
androidComponents.beforeVariants(androidComponents.selector().withBuildType("release")) { variant ->
    variant.hostTests[com.android.build.api.variant.HostTestBuilder.UNIT_TEST_TYPE]?.enable = true
}

tasks.withType<Test>().configureEach {
    // Android 16's FileDescriptor bridge in Robolectric needs this JDK 21 export.
    jvmArgs("--add-exports=java.base/jdk.internal.access=ALL-UNNAMED")
}
// Golden panel-frame sequences (#77) are test inputs; -PupdateGolden rewrites them from this run
// (only after the owner decided from the BEFORE/AFTER pairs).
tasks.withType<Test>().matching { it.name == "testBenchmarkUnitTest" }.configureEach {
    inputs.dir("src/test/golden").withPathSensitivity(PathSensitivity.RELATIVE)
    if (providers.gradleProperty("updateGolden").isPresent) {
        systemProperty("golden.update", "true")
        outputs.upToDateWhen { false }
    }
}
// Release host tests are the ones written for release (src/testRelease); the shared suite runs on the lab build.
tasks.withType<Test>().matching { it.name == "testReleaseUnitTest" }.configureEach {
    filter { includeTestsMatching("ch.og.dictation.storage.Release*") }
}

// Release and benchmark builds fail without the key instead of falling back to debug signing.
val checkReleaseSigning by tasks.registering {
    val problem = signingProblem
    doLast {
        if (problem != null) {
            throw GradleException("Release signing not configured: $problem. Run tools/set-signing-password.sh.")
        }
    }
}
tasks.matching { it.name.matches(Regex("pre(Release|Benchmark)(AndroidTest)?Build")) }
    .configureEach { dependsOn(checkReleaseSigning) }

dependencies {
    implementation("com.google.android.material:material:1.14.0")
    // Recognizer runtime (ADR-003). tools/assets/fetch-assets.sh provides the AAR and the model assets.
    implementation(files(runtimeAar))
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.17")
    // Real org.json for laptop unit tests of Variant.parse (the Android stub throws "not mocked").
    testImplementation("org.json:json:20240303")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test:rules:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
