(function () {
  'use strict';

  var configEl = document.getElementById('e3ConfigData');
  if (!configEl) return;

  var CONFIG = {};
  try {
    CONFIG = JSON.parse(configEl.textContent || '{}');
  } catch (err) {
    return;
  }

  var form = document.getElementById('fnbSurveyForm');
  if (!form) return;

  var TAGS_BY_TIER = CONFIG.tagsByTier || {};
  var CSAT_CAPTIONS = CONFIG.csatCaptions || {};
  var STUB_HIGH = CONFIG.stubHigh || { eyebrow: 'CUỐNG VÉ PHẢN HỒI', desc: 'Cảm ơn Quý khách đã dành thời gian chia sẻ cùng nhà hàng' };
  var STUB_LOW = CONFIG.stubLow || { eyebrow: 'ƯU TIÊN PHẢN HỒI', desc: 'Quản lý chi nhánh sẽ liên hệ lắng nghe trực tiếp' };

  var state = {
    csat: 0,
    nps: null,
    tags: new Set(),
    otherOpen: false,
    billOpen: false,
    submitting: false
  };

  var svgCheck = function (s) {
    s = s || 11;
    return '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
  };
  var svgPlus = function (s) {
    s = s || 11;
    return '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14"/><path d="M5 12h14"/></svg>';
  };

  function esc(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function getTierKey(csat) {
    if (!csat) return 'default';
    if (csat <= 2) return 'low';
    if (csat === 3) return 'mid';
    return 'high';
  }

  function getPillPlacement(nps) {
    if (nps === null) {
      return { left: '50%', tx: '-50%', text: 'Kéo thanh trượt hoặc chạm 0–10', hasVal: false };
    }
    var pct = ((nps + 0.5) / 11) * 100;
    var tx = '-50%';
    if (nps <= 1) tx = '-12%';
    else if (nps >= 9) tx = '-88%';
    var label = nps >= 9 ? 'Rất sẵn lòng' : nps >= 7 ? 'Có thể giới thiệu' : nps >= 5 ? 'Trung bình' : 'Cần cải thiện';
    return { left: pct.toFixed(2) + '%', tx: tx, text: nps + '/10 · ' + label, hasVal: true };
  }

  function getRangeBg(nps) {
    if (nps === null) return 'var(--fnb-survey-border-soft)';
    var pct = (nps / 10) * 100;
    return 'linear-gradient(to right, var(--fnb-survey-brand) 0%, var(--fnb-survey-brand) ' + pct + '%, var(--fnb-survey-border-soft) ' + pct + '%, var(--fnb-survey-border-soft) 100%)';
  }

  var toastTimer = null;
  function showToast(msg) {
    var el = document.getElementById('e3Toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('is-visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.classList.remove('is-visible');
    }, 2600);
  }

  var csatHidden = document.getElementById('e3CsatInput');
  var npsHidden = document.getElementById('e3NpsInput');
  var feedbackHidden = document.getElementById('feedbackCombinedInput');
  var noteInput = document.getElementById('e3NoteInput');

  function syncFeedbackHidden() {
    if (!feedbackHidden) return;
    var parts = Array.from(state.tags);
    if (state.otherOpen && noteInput) {
      var custom = noteInput.value.trim();
      if (custom) parts.push(custom);
    }
    feedbackHidden.value = parts.join('; ');
  }

  function syncReadyCta() {
    var btn = document.getElementById('e3SubmitBtn');
    if (btn) btn.classList.toggle('is-ready', state.csat > 0 && state.nps !== null);
  }

  function syncStubMessage() {
    var isCritical = state.csat > 0 && state.csat <= 2;
    var isWarning = state.csat === 3 && state.nps !== null && state.nps <= 4;
    var stubMsg = (isCritical || isWarning) ? STUB_LOW : STUB_HIGH;
    var stubLabel = document.getElementById('e3StubLabel');
    var stubDesc = document.getElementById('e3StubDesc');
    if (stubLabel) stubLabel.textContent = stubMsg.eyebrow;
    if (stubDesc) stubDesc.textContent = stubMsg.desc;
  }

  function renderTags(animateIn) {
    var wrap = document.getElementById('e3TagsWrap');
    if (!wrap) return;
    var list = TAGS_BY_TIER[getTierKey(state.csat)] || TAGS_BY_TIER['default'] || [];
    var animCls = animateIn ? ' is-entering' : '';
    var chips = list.map(function (t, idx) {
      var sel = state.tags.has(t);
      return '<button type="button" class="e3-chip' + (sel ? ' is-selected' : '') + animCls + '" style="--chip-i:' + idx + '" data-e3-tag="' + esc(t) + '">' + (sel ? svgCheck(11) : svgPlus(11)) + '<span>' + esc(t) + '</span></button>';
    }).join('');
    var otherChip = '<button type="button" class="e3-chip' + (state.otherOpen ? ' is-selected' : '') + animCls + '" style="--chip-i:' + list.length + '" id="e3OtherChip">' + (state.otherOpen ? svgCheck(11) : svgPlus(11)) + '<span>Ý kiến khác</span></button>';
    wrap.innerHTML = chips + otherChip;
  }

  // 1. Bill Expander
  var billBtn = document.getElementById('e3BillToggle');
  var billCollapse = document.getElementById('e3BillCollapse');
  if (billBtn && billCollapse) {
    billBtn.addEventListener('click', function () {
      state.billOpen = !state.billOpen;
      billBtn.classList.toggle('is-open', state.billOpen);
      billBtn.setAttribute('aria-expanded', String(state.billOpen));
      billCollapse.classList.toggle('is-open', state.billOpen);
    });
  }

  // 2. CSAT 1-5 Sliding Segmented Pill
  var starsGroup = document.getElementById('e3StarsGroup');
  if (starsGroup) {
    starsGroup.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-e3-star]');
      if (!btn) return;
      var n = Number(btn.getAttribute('data-e3-star'));
      var prevTier = getTierKey(state.csat);
      state.csat = state.csat === n ? 0 : n;
      if (csatHidden) csatHidden.value = state.csat > 0 ? String(state.csat) : '';
      var nextTier = getTierKey(state.csat);

      if (prevTier !== nextTier) {
        var valid = new Set(TAGS_BY_TIER[nextTier] || []);
        state.tags.forEach(function (t) {
          if (!valid.has(t)) state.tags.delete(t);
        });
      }

      starsGroup.querySelectorAll('[data-e3-star]').forEach(function (el) {
        var active = state.csat === Number(el.getAttribute('data-e3-star'));
        el.classList.toggle('is-active', active);
        el.setAttribute('aria-pressed', String(active));
      });

      var pill = document.getElementById('e3SegPill');
      if (pill) {
        pill.classList.toggle('is-visible', state.csat > 0);
        var shift = state.csat > 0 ? (state.csat - 1) * 100 : 0;
        pill.style.transform = 'translateX(' + shift + '%) scale(' + (state.csat > 0 ? '1' : '0.88') + ')';
      }

      var badge = document.getElementById('e3CsatBadge');
      if (badge) {
        badge.textContent = state.csat > 0 ? state.csat + '/5 SAO' : '--/5';
        badge.classList.toggle('is-picked', state.csat > 0);
      }

      var cap = document.getElementById('e3CsatCaption');
      if (cap) {
        cap.textContent = CSAT_CAPTIONS[String(state.csat)] || '';
        cap.classList.remove('is-pop');
        void cap.offsetWidth;
        cap.classList.add('is-pop');
      }

      var csatAlert = document.getElementById('e3CsatAlert');
      if (csatAlert) csatAlert.classList.remove('is-visible');

      syncStubMessage();

      if (prevTier !== nextTier) {
        renderTags(true);
      }
      syncFeedbackHidden();
      syncReadyCta();
    });
  }

  // 3. NPS 0-10 Magnetic Slider + Tap Ticks
  function updateNps(val) {
    state.nps = val;
    if (npsHidden) npsHidden.value = state.nps !== null ? String(state.nps) : '';
    var rangeEl = document.getElementById('e3NpsRange');
    var floatPill = document.getElementById('e3FloatPill');
    var readout = document.getElementById('e3NpsReadout');
    var ticksRow = document.getElementById('e3TicksRow');

    if (rangeEl) {
      rangeEl.classList.toggle('is-unpicked', state.nps === null);
      rangeEl.value = state.nps !== null ? String(state.nps) : '5';
      rangeEl.style.background = getRangeBg(state.nps);
    }
    if (floatPill) {
      var p = getPillPlacement(state.nps);
      floatPill.textContent = p.text;
      floatPill.style.left = p.left;
      floatPill.style.transform = 'translateX(' + p.tx + ')';
      floatPill.classList.toggle('has-val', p.hasVal);
    }
    if (readout) {
      readout.textContent = state.nps !== null ? state.nps + '/10' : '--/10';
      readout.classList.toggle('is-picked', state.nps !== null);
    }
    if (ticksRow) {
      ticksRow.querySelectorAll('[data-e3-nps]').forEach(function (btn) {
        var active = state.nps === Number(btn.getAttribute('data-e3-nps'));
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-pressed', String(active));
      });
    }
    var npsAlert = document.getElementById('e3NpsAlert');
    if (npsAlert) npsAlert.classList.remove('is-visible');
    syncStubMessage();
    syncReadyCta();
  }

  var npsRange = document.getElementById('e3NpsRange');
  if (npsRange) {
    npsRange.addEventListener('input', function () {
      updateNps(Number(npsRange.value));
    });
    npsRange.addEventListener('pointerdown', function () {
      if (state.nps === null) updateNps(Number(npsRange.value));
    });
  }

  var ticksRow = document.getElementById('e3TicksRow');
  if (ticksRow) {
    ticksRow.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-e3-nps]');
      if (!btn) return;
      var k = Number(btn.getAttribute('data-e3-nps'));
      updateNps(state.nps === k ? null : k);
    });
  }

  // 4. Quick Tags & Expandable Note
  var tagsWrap = document.getElementById('e3TagsWrap');
  var noteCollapse = document.getElementById('e3NoteCollapse');
  if (tagsWrap) {
    tagsWrap.addEventListener('click', function (e) {
      var tagBtn = e.target.closest('[data-e3-tag]');
      if (tagBtn) {
        var label = tagBtn.getAttribute('data-e3-tag');
        if (state.tags.has(label)) {
          state.tags.delete(label);
          tagBtn.classList.remove('is-selected');
          var svg1 = tagBtn.querySelector('svg');
          if (svg1) svg1.outerHTML = svgPlus(11);
        } else {
          state.tags.add(label);
          tagBtn.classList.add('is-selected');
          var svg2 = tagBtn.querySelector('svg');
          if (svg2) svg2.outerHTML = svgCheck(11);
        }
        syncFeedbackHidden();
        return;
      }
      if (e.target.closest('#e3OtherChip')) {
        state.otherOpen = !state.otherOpen;
        var chip = document.getElementById('e3OtherChip');
        if (chip) {
          chip.classList.toggle('is-selected', state.otherOpen);
          var svg3 = chip.querySelector('svg');
          if (svg3) svg3.outerHTML = state.otherOpen ? svgCheck(11) : svgPlus(11);
        }
        if (noteCollapse) noteCollapse.classList.toggle('is-open', state.otherOpen);
        if (state.otherOpen && noteInput) {
          setTimeout(function () { noteInput.focus(); }, 140);
        }
        syncFeedbackHidden();
      }
    });
  }

  if (noteInput) {
    noteInput.addEventListener('input', syncFeedbackHidden);
  }

  // Initial render of default quick tags
  renderTags(false);
  syncFeedbackHidden();

  // 5. Dual-Mode Submit (AJAX + 640ms Tear-Off Ceremony)
  var submitBtn = document.getElementById('e3SubmitBtn');
  var submitLabelEl = document.getElementById('e3SubmitBtnLabel');

  function setSubmitting(loading) {
    state.submitting = loading;
    if (submitBtn) submitBtn.disabled = loading;
    if (submitLabelEl) {
      submitLabelEl.textContent = loading ? 'Đang xác nhận...' : 'Xác nhận & Xé cuống vé';
    }
  }

  function showServerAlert(msg) {
    var box = document.getElementById('e3ServerAlert');
    if (box) {
      var textEl = box.querySelector('span');
      if (textEl) textEl.textContent = msg;
      box.style.display = 'flex';
      box.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } else {
      showToast(msg);
    }
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (state.submitting) return;

    syncFeedbackHidden();

    if (!state.csat) {
      var csatAlert = document.getElementById('e3CsatAlert');
      var tray = document.getElementById('e3StarsGroup');
      var secCsat = document.getElementById('e3SecCsat');
      if (csatAlert) csatAlert.classList.add('is-visible');
      if (tray) {
        tray.classList.remove('is-shaking');
        void tray.offsetWidth;
        tray.classList.add('is-shaking');
      }
      if (secCsat) secCsat.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }

    if (state.nps === null) {
      var npsAlert = document.getElementById('e3NpsAlert');
      var sliderStage = document.getElementById('e3SliderStage');
      var secNps = document.getElementById('e3SecNps');
      if (npsAlert) npsAlert.classList.add('is-visible');
      if (sliderStage) {
        sliderStage.classList.remove('is-shaking');
        void sliderStage.offsetWidth;
        sliderStage.classList.add('is-shaking');
      }
      if (secNps) secNps.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }

    setSubmitting(true);

    fetch(form.getAttribute('action') || window.location.href, {
      method: 'POST',
      headers: {
        'X-Requested-With': 'XMLHttpRequest',
        'Accept': 'application/json'
      },
      body: new FormData(form),
      credentials: 'same-origin'
    })
      .then(function (resp) {
        return resp.json().catch(function () {
          throw new Error('Phản hồi không hợp lệ từ máy chủ.');
        });
      })
      .then(function (data) {
        var stage = document.getElementById('e3Stage');
        if (!data || !data.status) {
          throw new Error('Không thể xử lý phản hồi.');
        }

        if (data.status === 'error') {
          setSubmitting(false);
          showServerAlert(data.error || 'Vui lòng kiểm tra lại thông tin đánh giá.');
          return;
        }

        if (data.status === 'thanks') {
          var card = document.getElementById('e3PassCard');
          var swapToThanks = function () {
            if (stage && data.card_html) {
              stage.innerHTML = data.card_html;
            }
            window.scrollTo({ top: 0, behavior: 'instant' });
          };
          if (card) {
            card.classList.add('is-tearing');
            setTimeout(swapToThanks, 640);
          } else {
            swapToThanks();
          }
          return;
        }

        // cooldown-12h, bill-used, expired, 404
        if (stage && data.card_html) {
          stage.innerHTML = data.card_html;
        }
        window.scrollTo({ top: 0, behavior: 'instant' });
      })
      .catch(function () {
        setSubmitting(false);
        showToast('Không thể kết nối máy chủ, vui lòng thử lại.');
      });
  });
})();
