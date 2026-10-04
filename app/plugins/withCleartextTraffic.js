const { withAndroidManifest } = require('expo/config-plugins');

module.exports = function withCleartextTraffic(config) {
  return withAndroidManifest(config, async (config) => {
    const androidManifest = config.modResults.manifest;
    if (androidManifest.application && androidManifest.application.length > 0) {
      const mainApplication = androidManifest.application[0];
      mainApplication.$['android:usesCleartextTraffic'] = 'true';
    }
    return config;
  });
};
