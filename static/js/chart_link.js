// The charts of one page that mark the same point together (activity.js, ride_duplicate.js, together.js). Each page finds the point in its
// own charts; this shows it, and tells the page when the pointer moves over a chart or leaves it.
var ChartLink = {
  // Marks these points ([{ datasetIndex, index }]) on a chart, with their values. None: takes the marks away. A gap in a line has no mark.
  mark: function (chart, points) {
    var at = null;
    points = points.filter(function (p) {
      var el = chart.getDatasetMeta(p.datasetIndex).data[p.index];
      if (!el || el.skip || !isFinite(el.y)) return false;
      at = at || { x: el.x, y: el.y };
      return true;
    });
    if (!points.length && !chart.getActiveElements().length) return;
    chart.setActiveElements(points);
    chart.tooltip.setActiveElements(points, at || { x: 0, y: 0 });
    chart.update('none');
  },

  // Calls show(event, active) when the pointer or a finger moves on the chart, once a frame at most, and clear() when it leaves. After a
  // touch, the point stays until the next touch somewhere else.
  follow: function (chart, show, clear) {
    var canvas = chart.canvas, last = null, due = false, on = false;
    chart.options.onHover = function (e, active) {
      last = [e, active];
      if (due) return;
      due = true;
      requestAnimationFrame(function () {
        due = false;
        if (!last) return;                 // it left before the frame
        on = true;
        show(last[0], last[1]);
      });
    };
    function leave() {
      last = null;
      if (on) { on = false; clear(); }
    }
    canvas.addEventListener('mouseleave', leave);
    document.addEventListener('pointerdown', function (e) {
      if (!on || e.target === canvas) return;
      canvas.dispatchEvent(new MouseEvent('mouseout'));        // Chart.js then forgets the touch too
      leave();
    });
  }
};
