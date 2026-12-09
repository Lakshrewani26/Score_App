import java.io.FileInputStream
import java.util.Properties
import org.gradle.api.GradleException

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

val keystorePropertiesFile = rootProject.file("key.properties")
val keystoreProperties = Properties()
if (keystorePropertiesFile.exists()) {
    FileInputStream(keystorePropertiesFile).use { keystoreProperties.load(it) }
}

val requiredSigningKeys = listOf("storeFile", "storePassword", "keyAlias", "keyPassword")
val missingSigningKeys = requiredSigningKeys.filter {
    keystoreProperties.getProperty(it).isNullOrBlank()
}
val configuredStoreFilePath = keystoreProperties.getProperty("storeFile")?.trim()
val hasValidReleaseKeystore =
    keystorePropertiesFile.exists() &&
        missingSigningKeys.isEmpty() &&
        !configuredStoreFilePath.isNullOrEmpty() &&
        rootProject.file(configuredStoreFilePath).exists()

android {
    namespace = "com.scoreone.app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.scoreone.app"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    buildFeatures {
        resValues = true
    }

    flavorDimensions += "env"
    productFlavors {
        create("production") {
            dimension = "env"
            applicationId = "com.scoreone.app"
            resValue("string", "app_name", "ScoreOne")
        }
        create("staging") {
            dimension = "env"
            applicationId = "com.scoreone.app.staging"
            resValue("string", "app_name", "ScoreOne Staging")
        }
    }

    signingConfigs {
        create("release") {
            if (hasValidReleaseKeystore) {
                storeFile = rootProject.file(configuredStoreFilePath!!)
                storePassword = keystoreProperties.getProperty("storePassword")
                keyAlias = keystoreProperties.getProperty("keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            // Staging release continues to use debug signing; productionRelease is wired to
            // the dedicated release signingConfig below.
            signingConfig = signingConfigs.getByName("debug")
        }
    }
}

androidComponents {
    onVariants(
        selector()
            .withFlavor("env" to "production")
            .withBuildType("release")
    ) { variant ->
        val isProductionReleaseTask = gradle.startParameter.taskNames.any { task ->
            task.contains("production", ignoreCase = true) &&
                task.contains("release", ignoreCase = true)
        }
        if (!hasValidReleaseKeystore) {
            if (isProductionReleaseTask) {
                val reason = when {
                    !keystorePropertiesFile.exists() ->
                        "android/key.properties file not found at ${keystorePropertiesFile.absolutePath}."
                    missingSigningKeys.isNotEmpty() ->
                        "Missing required properties in android/key.properties: ${missingSigningKeys.joinToString(", ")}."
                    else ->
                        "Configured storeFile does not exist."
                }
                throw GradleException(
                    "Production release signing is not configured: $reason"
                )
            }
        } else {
            variant.signingConfig.setConfig(android.signingConfigs.getByName("release"))
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
