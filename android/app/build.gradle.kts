import java.util.Properties

plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

// A versão vem do package.json: 1.2.3 vira o código 10203.
val appVersion = Regex("\"version\":\\s*\"(\\d+\\.\\d+\\.\\d+)\"").find(rootProject.file("../package.json").readText())!!.groupValues[1]
// Assinatura de lançamento: android/keystore.properties, fora do git (docs/INSTALACAO.md). Sem ele, o APK de lançamento sai sem assinatura.
val signing = Properties().apply { val f = rootProject.file("keystore.properties"); if (f.exists()) f.inputStream().use { load(it) } }

android {
    namespace = "br.smartac.universal"
    compileSdk = 36
    defaultConfig {
        applicationId = "br.smartac.universal"
        minSdk = 24
        targetSdk = 35
        versionCode = appVersion.split('.').map(String::toInt).let { (a, b, c) -> a * 10000 + b * 100 + c }
        versionName = appVersion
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
