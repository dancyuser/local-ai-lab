# Power budget

AC estimate = (host DC + sum GPU DC) / PSU efficiency. Design ceiling 1000 W AC; prefer headroom, validate electrical installation and measure peak/steady loads. Example host 170 W and efficiency 0.90: 1x3090 at 250 W = 467 W; 2x = 744 W; 3x = 1022 W; 4x V100 at 300 W = 1522 W. Hypothetical, not measurements. Never equate PSU rating with draw. Record idle, peak, sustained, GPU power limit, wall meter, temperature and noise. No household details in public data.
