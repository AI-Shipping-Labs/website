(function () {
    "use strict";

    // This document contains no account data. Its iframe loads without a
    // referrer, and the URL given to the SDK is a clean first-party path.
    if (window.parent === window || document.referrer) return;
    const config = JSON.parse(document.getElementById("meta-measurement-config").textContent);
    history.replaceState(null, "", config.path);

    const pixel = function () {
        if (pixel.callMethod) {
            pixel.callMethod.apply(pixel, arguments);
        } else {
            pixel.queue.push(arguments);
        }
    };
    pixel.queue = [];
    pixel.push = pixel;
    pixel.loaded = true;
    pixel.version = "2.0";
    window.fbq = pixel;
    window._fbq = pixel;

    pixel("set", "autoConfig", false, config.datasetId);
    pixel("init", config.datasetId);
    if (config.slug) {
        pixel("trackSingle", config.datasetId, "PageView");
        pixel("trackSingle", config.datasetId, "ViewContent", {
            content_ids: [config.slug],
            content_type: "product",
        });
    }
    if (config.registrationId) {
        pixel("trackSingle", config.datasetId, config.registrationEvent, {}, {
            eventID: config.registrationId,
        });
    }

    const script = document.createElement("script");
    script.async = true;
    script.referrerPolicy = "no-referrer";
    script.src = config.intercepted
        ? "/accounts/meta-intercept-sdk.js"
        : "https://connect.facebook.net/en_US/fbevents.js";
    document.head.appendChild(script);
})();
