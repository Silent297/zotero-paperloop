/*
 * PaperLoop bootstrap (Zotero 7+ / 10.x plugin framework).
 *
 * Deliberately dependency-free and un-bundled: it only registers the chrome package,
 * loads the built bundle into a private scope and forwards the lifecycle callbacks.
 * Everything registered here is torn down again in shutdown().
 */

var chromeHandle = null;
var scope = null;

function install() {}

async function startup({ id, version, rootURI }) {
  await Zotero.initializationPromise;
  await Zotero.unlockPromise;

  try {
    const aomStartup = Components.classes["@mozilla.org/addons/addon-manager-startup;1"]
      .getService(Components.interfaces.amIAddonManagerStartup);
    const manifestURI = Services.io.newURI(rootURI + "manifest.json");
    chromeHandle = aomStartup.registerChrome(manifestURI, [
      ["content", "paperloop", rootURI + "content/"],
    ]);
  }
  catch (error) {
    Zotero.logError("PaperLoop: chrome registration failed: " + error);
  }

  scope = { rootURI, id, version };
  Services.scriptloader.loadSubScript(rootURI + "content/paperloop.js", scope);

  const api = scope.PaperLoopPlugin;
  if (!api || typeof api.startup !== "function") {
    throw new Error("PaperLoop: bundle did not expose PaperLoopPlugin");
  }
  await api.startup({ id, version, rootURI });
}

function onMainWindowLoad({ window }) {
  if (scope && scope.PaperLoopPlugin) {
    scope.PaperLoopPlugin.onMainWindowLoad(window);
  }
}

function onMainWindowUnload({ window }) {
  if (scope && scope.PaperLoopPlugin) {
    scope.PaperLoopPlugin.onMainWindowUnload(window);
  }
}

function shutdown() {
  try {
    if (scope && scope.PaperLoopPlugin) {
      scope.PaperLoopPlugin.shutdown();
    }
  }
  catch (error) {
    Zotero.logError("PaperLoop: shutdown failed: " + error);
  }
  scope = null;

  try {
    if (chromeHandle) {
      chromeHandle.destruct();
    }
  }
  catch (error) {
    Zotero.logError("PaperLoop: chrome deregistration failed: " + error);
  }
  chromeHandle = null;
}

function uninstall() {}
