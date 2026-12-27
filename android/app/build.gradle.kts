import java.util.Properties

plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

// Assinatura de lançamento: crie android/keystore.properties (fora do git). Sem ele, só o APK de teste é gerado assinado.
val signing = Properties().apply { val f = rootProject.file("keystore.properties"); if (f.exists()) f.inputStream().use { load(it) } }

android {
    namespace = "br.smartac.universal"
    compileSdk = 36
    defaultConfig {
        applicationId = "br.smartac.universal"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
    }
    signingConfigs {
        if (signing.isNotEmpty()) create("release") {
            storeFile = rootProject.file(signing.getProperty("storeFile")); storePassword = signing.getProperty("storePassword")
            keyAlias = signing.getProperty("keyAlias"); keyPassword = signing.getProperty("keyPassword")
        }
    }
    buildTypes {
        release { isMinifyEnabled = false; signingConfig = signingConfigs.findByName("release") }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    buildFeatures { buildConfig = true }
    lint { abortOnError = true; warningsAsErrors = false }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }

dependencies {
    testImplementation("junit:junit:4.13.2")
}

// A interface vem do build web: "npm run android:assets" copia dist/ para cá.
val webAssets = file("src/main/assets/www/index.html")
tasks.named("preBuild") { doFirst { if (!webAssets.exists()) throw GradleException("Falta a interface. Rode antes, na raiz do projeto: npm run android:assets") } }
