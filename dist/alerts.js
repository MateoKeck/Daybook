/* Notification permission belongs to the browser which installed Daybook. */
window.DaybookAlerts = (() => {
  function keyBytes(value) {
    const raw = atob(value.replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, char => char.charCodeAt(0));
  }

  function sameKey(subscription, key) {
    const previous = subscription.options?.applicationServerKey;
    if (!previous) return true;
    const bytes = new Uint8Array(previous);
    return bytes.length === key.length && bytes.every((b, index) => b === key[index]);
  }

  function device(api, browser = window) {
    const nav = browser.navigator;
    const appleMobile = /iPad|iPhone|iPod/.test(nav.userAgent || '') ||
      (nav.platform === 'MacIntel' && nav.maxTouchPoints > 1);
    const needsHomeScreen = appleMobile && !nav.standalone && !browser.matchMedia?.('(display-mode: standalone)').matches;
    const support = !needsHomeScreen && browser.isSecureContext && nav.serviceWorker &&
      browser.PushManager && browser.Notification;
    let registration, config;
    const current = () => registration.pushManager.getSubscription();
    async function inspect() {
      config = await api('alerts/config');
      // A successful configuration read establishes that this is the Mac-backed origin.
      if (support) {
        await browser.navigator.serviceWorker.register('/alert-worker.js', {scope:'/'});
        registration = await browser.navigator.serviceWorker.ready;
      }
      const subscription = registration && await current();
      return {config, supported:Boolean(support), needsHomeScreen, subscribed:Boolean(subscription),
        needsReconnect:subscription && config.public_key && !sameKey(subscription, keyBytes(config.public_key)),
        permission:browser.Notification?.permission,
        speech:Boolean(browser.SpeechRecognition || browser.webkitSpeechRecognition)};
    }
    async function connect() {
      if (!registration || !config?.enabled || !config.public_key) {
        throw Error('Enable Web Push on the Mac first, then check setup again.');
      }
      // Called directly by the Enable button while user activation is present.
      if (browser.Notification.permission !== 'granted' &&
          await browser.Notification.requestPermission() !== 'granted') {
        throw Error('Allow Daybook notifications in device settings, then try again.');
      }
      const key = keyBytes(config.public_key);
      let subscription = await current();
      if (subscription && !sameKey(subscription, key)) {
        await disconnect(subscription);
        subscription = null;
      }
      if (!subscription) {
        subscription = await registration.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:key});
      }
      await api('alerts/subscribe', 'POST', {subscription:subscription.toJSON()});
      return subscription;
    }
    async function disconnect(subscription) {
      subscription ||= await current();
      if (!subscription) return;
      await api('alerts/unsubscribe', 'POST', {endpoint:subscription.endpoint});
      if (!await subscription.unsubscribe() && await current()) {
        throw Error('The Mac stopped notifications. Try again to clear this browser’s subscription.');
      }
    }
    async function test() {
      const subscription = await current();
      if (!subscription || !config?.public_key || !sameKey(subscription, keyBytes(config.public_key))) {
        throw Error('Enable notifications for this device again before sending a test.');
      }
      // The browser can retain its subscription across a Mac restart or restore.
      await api('alerts/subscribe', 'POST', {subscription:subscription.toJSON()});
      return api('alerts/test', 'POST', {endpoint:subscription.endpoint});
    }
    return {inspect, connect, disconnect, test};
  }

  let activeDialog;
  function open({api, connected, info, html, btn}) {
    if (activeDialog?.open) return;
    const phoneGuide = '<a href="https://github.com/MateoKeck/Daybook/blob/main/PHONE.md" target="_blank" rel="noopener noreferrer">Phone setup guide</a>';
    if (!connected()) {
      info('Check my setup','<p>Open the private HTTPS address from your Mac to check its calendars and set up alerts on this device.</p>'+phoneGuide);
      return;
    }
    const local = device(api);
    const dialog = info('Check my setup',
      '<p data-setup-details>Checking your Mac and this device…</p><div class="dbx-controls" data-alert-controls></div>'+
      '<p role="status" data-alert-status></p>'+
      '<details><summary>Calendar updates</summary><p>Ask “If a meeting moves into my lunch break, let me know and find another open half hour.” To turn it off, say “Stop lunch alerts.”</p>'+
      '<p>Use “Catch me up since we last spoke” to read changes. Say “Stop calendar catch-up” to stop tracking calendar changes for catch-ups.</p></details>'+
      '<div class="dbx-controls">'+phoneGuide+'<a href="https://github.com/MateoKeck/Daybook/blob/main/ALERTS.md" target="_blank" rel="noopener noreferrer">Alert setup guide</a></div>');
    activeDialog = dialog;
    const details = dialog.querySelector('[data-setup-details]');
    const controls = dialog.querySelector('[data-alert-controls]');
    const status = dialog.querySelector('[data-alert-status]');
    async function refresh() {
      controls.replaceChildren();
      const {config, supported, needsHomeScreen, subscribed, needsReconnect, permission, speech} = await local.inspect();
      const lines = ['This device reached Daybook on your Mac.'];
      lines.push(['google', 'apple'].map(id =>
        (id === 'google' ? 'Google' : 'Apple')+' Calendar '+(config.configured_calendars?.[id] ? 'configured' : 'needs setup')
      ).join(' · ')+'.');
      lines.push(speech ? 'Try Dictate in Assistant to check what the microphone heard.' : 'Use keyboard dictation to test spoken input.');
      if (!config.enabled || !config.public_key) lines.push('On the Mac, install requirements.txt, set DAYBOOK_PUSH_CONTACT to mailto: followed by your email address, and restart Daybook.');
      else if (needsHomeScreen) lines.push('In Safari, share this private HTTPS page, choose Add to Home Screen, and open Daybook from its icon.');
      else if (!supported) lines.push('This browser cannot receive Web Push here. On iPhone, open the private HTTPS app from its Home Screen icon.');
      else if (permission === 'denied') lines.push('Notifications are blocked. Allow Daybook notifications in device settings.');
      else if (needsReconnect) lines.push('Your Mac’s notification key changed. Reconnect this device.');
      else if (subscribed) lines.push('This browser has a subscription. Send a test to check delivery.');
      details.innerHTML = lines.map(html).join('<br>');
      if (config.enabled && config.public_key && supported && permission !== 'denied') {
        controls.innerHTML = btn(needsReconnect ? 'Reconnect alerts' : subscribed ? 'Send test alert' : 'Enable alerts', subscribed && !needsReconnect ? 'test' : 'connect', 'primary');
      }
      if (subscribed) controls.insertAdjacentHTML('beforeend',btn('Turn off alerts','disconnect'));
    }
    controls.onclick = async event => {
      const button = event.target.closest('button[data-x]');
      if (!button || button.disabled) return;
      for (const control of controls.querySelectorAll('button')) control.disabled = true;
      try {
        const action = button.dataset.x;
        if (action === 'connect') { await local.connect(); status.textContent = 'Alerts enabled for this device.'; }
        if (action === 'disconnect') { await local.disconnect(); status.textContent = 'Alerts turned off for this device.'; }
        if (action === 'test') { const result = await local.test(); status.textContent = result.message; }
      } catch (error) { status.textContent = error.message; }
      await refresh().catch(error => { status.textContent = error.message; });
    };
    refresh().catch(error => {
      details.textContent = 'Setup check could not finish. Reopen it after checking your Mac connection.';
      status.textContent = error.message;
    });
  }
  return {device, open};
})();
