# F2.1 setup check: r2plus1d_18

- device: cuda Tesla T4, torch 2.14.1+cu130
- parameters: 31,300,638
- weights: `R2Plus1D_18_Weights.KINETICS400_V1`, Kinetics-400 {'acc@1': 67.463, 'acc@5': 86.175}
- preset `r2plus1d_18` matches the weights: {'crop': True, 'mean_std': True}
- input [8, 3, 16, 112, 112], scores in 0..1: True, NaN: False
- model time per clip: 13.9 ms (batch 1), 10.7 ms (batch 8)
- loading (cached clip): 1146 ms per clip
- fight model alone at one 5 s window per second: about 71 camera(s)
