// The first visit opens the page in the likely language of the place, judged by the time zone
// of the computer. Nothing is sent anywhere. A choice made by hand always wins.
(function () {
  var here = document.documentElement.lang;
  var wanted = null;
  try { wanted = localStorage.getItem("page-language"); } catch (e) {}
  if (!wanted && here === "en" && !/bot|crawl|spider/i.test(navigator.userAgent)) {
    var zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone === "Asia/Tehran" || zone === "Asia/Kabul") wanted = "fa";
  }
  if (wanted === "fa" && here === "en") location.replace("fa/" + location.hash);
  document.documentElement.classList.add("js");
  document.addEventListener("click", function (event) {
    var link = event.target.closest && event.target.closest("[data-language]");
    if (link) try { localStorage.setItem("page-language", link.dataset.language); } catch (e) {}
  });
})();
