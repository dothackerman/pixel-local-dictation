import java.io.StringReader
import java.time.Duration
import java.util.Properties

plugins {
    id("com.android.application")
}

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

val sherpaOnnxVersion = "1.13.8"
val runtimeAar = file("libs/sherpa-onnx-$sherpaOnnxVersion.aar")

android {
    namespace = "ch.og.dictation"
    compileSdk { version = release(36) { minorApiLevel = 1 } }

    defaultConfig {
        applicationId = "ch.og.dictation"
        minSdk = 36
        targetSdk = 36
        versionCode = 13
        versionName = "0.3.0"
        ndk { abiFilters += "arm64-v8a" }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "SHERPA_ONNX_VERSION", "\"$sherpaOnnxVersion\"")
    }
    buildFeatures { buildConfig = true }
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
    androidResources { noCompress += listOf("onnx", "txt", "tflite") }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }
}

androidComponents.onVariants { variant ->
    val buildType = requireNotNull(variant.buildType)
    val abis = android.defaultConfig.ndk.abiFilters + android.buildTypes.getByName(buildType).ndk.abiFilters
    val markerTool = rootProject.layout.projectDirectory.file("tools/build_marker.py").asFile.path
    val markerLayout = if (buildType == "release") "owner" else "test"
    val identity = providers.exec {
        commandLine("python3", markerTool, "--native-abis=${abis.sorted().joinToString(",")}")
    }.standardOutput.asText
    val marker = identity.map { "layout=$markerLayout;${it.trim()}" }
    variant.manifestPlaceholders.put("buildMarker", marker)
    variant.hostTests.values.forEach { it.manifestPlaceholders.put("buildMarker", marker) }
    variant.androidTest?.let { test ->
        test.manifestPlaceholders.put("buildMarker", marker)
        test.packaging.jniLibs.useLegacyPackaging.set(true)
    }
}

androidComponents.beforeVariants(androidComponents.selector().withBuildType("debug")) { it.enable = false }
androidComponents.beforeVariants(androidComponents.selector().withBuildType("release")) { variant ->
    variant.hostTests[com.android.build.api.variant.HostTestBuilder.UNIT_TEST_TYPE]?.enable = true
}

tasks.withType<Test>().configureEach {
    jvmArgs("--add-exports=java.base/jdk.internal.access=ALL-UNNAMED")
    timeout.set(Duration.ofMinutes(30))
}
tasks.withType<Test>().matching { it.name == "testBenchmarkUnitTest" }.configureEach {
    inputs.dir("src/test/golden").withPathSensitivity(PathSensitivity.RELATIVE)
    if (providers.gradleProperty("updateGolden").isPresent) {
        systemProperty("golden.update", "true")
        outputs.upToDateWhen { false }
    }
}
tasks.withType<Test>().matching { it.name == "testReleaseUnitTest" }.configureEach {
    filter { includeTestsMatching("ch.og.dictation.storage.Release*") }
}

val checkReleaseSigning by tasks.registering {
    val problem = signingProblem
    doLast {
        if (problem != null) {
            throw GradleException("Release signing not configured: $problem. Run tools/signing/set-signing-password.sh.")
        }
    }
}
tasks.matching { it.name.matches(Regex("pre(Release|Benchmark)(AndroidTest)?Build")) }
    .configureEach { dependsOn(checkReleaseSigning) }

dependencies {
    implementation("com.google.android.material:material:1.14.0")
    implementation(files(runtimeAar))
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.17")
    testImplementation("org.json:json:20240303")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test:rules:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
