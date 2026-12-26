# Android app

A native Kotlin CogniBank app. `android/capture-sdk` mirrors the TypeScript SDK and runs the LSTM
autoencoder on the phone, so raw sensor data never leaves it. The trained model is already in
`capture-sdk/src/main/assets/model.tflite`.

You need Android Studio Hedgehog (2023.1) or newer, or a JDK 17 with SDK platform 34.
Minimum device version: Android 8.0 (API 26).

## Build and install

```bash
cd android
./gradlew :app:installDebug
```

## Reach the gateway

| Setup | Do this |
|---|---|
| Phone on USB, or emulator | `make android-tunnel` (runs `adb reverse tcp:8000 tcp:8000`), again after every reconnect |
| Emulator without the tunnel | build with `-PapiBase=http://10.0.2.2:8000` |
| Phone over Wi-Fi | build with `-PapiBase=http://<your-computer>:8000`, and allow that host in `app/src/main/res/xml/network_security_config.xml` |

Sign in as `genuine` / `Passw0rd!`; the one-time code is `123456`.

## Strong check

At high risk the server asks for a code and then a fingerprint. The fingerprint unlocks a key in the
Android Keystore that signs the server's challenge, and the gateway verifies that signature
against the public key bound to the device. Enrol a fingerprint in the system settings first; on an
emulator use *Extended controls → Fingerprint*.

## Tests

```bash
./gradlew :capture-sdk:connectedAndroidTest     # needs a device or emulator
```

`CanonicalTest` and `SignerTest` check the signing bytes against the same golden vector as the Python
and TypeScript tests. `AutoencoderTFLiteTest` compares the phone's result with the server model.

## After retraining the autoencoder

```bash
cp models/lstm_autoencoder_tflite/lstm_autoencoder@<version>/model.tflite \
   android/capture-sdk/src/main/assets/model.tflite
```
