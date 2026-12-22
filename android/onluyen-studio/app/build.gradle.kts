plugins {
  alias(libs.plugins.android.application)
  alias(libs.plugins.compose.compiler)
  id("com.chaquo.python")
}

val repoRoot = rootProject.projectDir.parentFile.parentFile

val syncPythonOnluyen by tasks.registering(Sync::class) {
  from(File(repoRoot, "onluyen")) {
    exclude("**/__pycache__/**", "**/*.pyc", "**/*.pyo")
  }
  into(layout.projectDirectory.dir("src/main/python/onluyen"))
}

tasks.named("preBuild").configure {
  dependsOn(syncPythonOnluyen)
}

tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }.configureEach {
  dependsOn(syncPythonOnluyen)
}

android {
  namespace = "com.onluyen.studio"
  compileSdk = 35

  defaultConfig {
    applicationId = "com.onluyen.studio"
    minSdk = 26
    targetSdk = 35
    versionCode = 23
    versionName = "3.0.0"

    ndk {
      abiFilters += listOf("arm64-v8a", "x86_64")
    }
  }

  buildTypes {
    release {
      isMinifyEnabled = false
      proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
    }
  }

  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }

  buildFeatures {
    compose = true
    aidl = false
    buildConfig = false
    shaders = false
  }

  packaging {
    resources {
      excludes += "/META-INF/{AL2.0,LGPL2.1}"
    }
  }
}

chaquopy {
  defaultConfig {
    version = "3.15"
    buildPython("C:/Users/111/AppData/Local/Programs/Python/Python315/python.exe")
    extractPackages("onluyen")
    pyc {
      src = false
    }
    pip {
      install("segno==1.6.6")
      install("certifi==2024.12.14")
    }
  }
}

dependencies {
  val composeBom = platform(libs.androidx.compose.bom)
  implementation(composeBom)

  implementation(libs.androidx.core.ktx)
  implementation(libs.androidx.lifecycle.runtime.ktx)
  implementation(libs.androidx.activity.compose)
  implementation(libs.androidx.compose.ui)
  implementation(libs.androidx.compose.material3)

  testImplementation(libs.junit)
}
