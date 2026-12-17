# OptiCam-Retail: References, Standards & Citations

> **Plain-English Guide:** This file lists every external standard, academic paper, mathematical theorem, and retail guideline used in OptiCam, along with **one-line explanations of what role each plays**. For definitions of technical acronyms (`DORI`, `BIP`, `SOCP`, `SemGA`, `Kneedle`, `TOST`, `Sobol`, `AHP`, `CRAVED`), see [GLOSSARY.md](GLOSSARY.md).

---

## 1. Surveillance Optical & Video Standards

1. **IEC 62676-4:2014** — *Video surveillance systems for use in security applications — Part 4: Application guidelines*. International Electrotechnical Commission (2014) *(superseded in October 2025 by **IEC 62676-4:2025 Ed. 2.0**, which introduces a 7-tier OODPCVS scale raising positive validation to `500 PPM`; OptiCam retains the widely deployed 2014 DORI baseline)*.  
   - **Role in OptiCam:** Defines the **DORI** (Detection `>= 25 PPM`, Observation `>= 62.5 PPM`, Recognition `>= 125 PPM`, Identification `>= 250 PPM`) pixel-density tiers and the `1.6 m` standard standing human target height (Rotakin); OptiCam models the `1.6 m` horizontal face evaluation plane and the `1.0 m` secondary hand/shelf-reach tier (`DUAL_HEIGHT_SCORING`, `handCoverage >= 62.5 PPM`) as retail-domain geometric extensions used in [`optics.ts`](frontend/src/core/optics.ts) and [`greedy_optimizer.py`](backend/greedy_optimizer.py).

---

## 2. Camera Placement & Visual Sensor Network Literature

2. **Erdem, U. M., & Sclaroff, S. (2006).** *Automated camera layout to satisfy task-specific and floor plan-specific coverage requirements.* Computer Vision and Image Understanding, 103(3), 156–169. [PDF](https://cs-web.bu.edu/groups/ivc/pubs/ErdemSclaroffCVIU2006.pdf)  
   - **Role in OptiCam:** Benchmarked in both fixed-$K$ Max-Coverage and unconstrained 0–1 BIP Set-Cover modes (`25 PPM`, `250 PPM`, Hot-Spot Prob. 4).

3. **Yao, Y., Chen, C.-H., Abidi, B., Page, D., Koschan, A., & Abidi, M. (2010).** *Can You See Me Now? Sensor Positioning for Automated and Persistent Surveillance.* IEEE Transactions on Systems, Man, and Cybernetics—Part B (Cybernetics), 40(1), 101–115.  
   - **Role in OptiCam:** Verified primary authorship record (correcting misattribution to "Liu et al., ICDSC 2010" in external notes); builds upon Erdem & Sclaroff's formulation.

4. **Wang, C., Qi, F., Shi, G., & Wang, X. (2013).** *A Sparse Representation-Based Deployment Method for Optimizing the Observation Quality of Camera Networks.* Sensors, 13(9), 11453–11475. [DOI](https://doi.org/10.3390/s130911453) | [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC3821344/)  
   - **Role in OptiCam:** Implemented via $\ell_1$-relaxed SOCP (`clarabel`) in Uniform and Wall+Critical modes (`Wang-13-Unif`, `Wang-13-Crit`) for cross-paper comparison.

5. **Kim, J., Ham, Y., Chung, Y., & Chi, S. (2019).** *Systematic Camera Placement Framework for Operation-Level Visual Monitoring on Construction Jobsites.* Journal of Construction Engineering and Management (ASCE), 145(4), 04019019. [DOI](https://doi.org/10.1061/(ASCE)CO.1943-7862.0001636)  
   - **Role in OptiCam:** Implemented Semantic-Cost Genetic Algorithm (`Kim-19 SemGA`) optimizing spatial Weighted Visual Coverage Rate (WVCR) without multi-tier DORI utility (`Ablation 1`).

6. **Aziz, T., et al. (2024).** *BIM-Based Framework for Optimization of CCTV Surveillance in Buildings.* Journal of Information Technology in Construction (ITcon), Vol. 29, 894–913. [DOI](https://doi.org/10.36680/j.itcon.2024.039) | [PDF](https://www.itcon.org/papers/2024_39-ITcon-Aziz.pdf)  
   - **Role in OptiCam:** Implemented continuous ceiling GA #3 (`Aziz-24 GA#3`) with 2D ceiling visibility and binary ROI fitness.

---

## 3. Submodular Optimization, Numerical Convergence & Statistical Methods

7. **Nemhauser, G. L., Wolsey, L. A., & Fisher, M. L. (1978).** *An analysis of approximations for maximizing submodular set functions—I.* Mathematical Programming, 14(1), 265–294.  
   - **Role in OptiCam:** Establishes the $(1 - 1/e) \approx 63.21\%$ worst-case approximation bound for monotone submodular greedy maximization.

8. **Filmus, Y., & Ward, J. (2014).** *Monotone Submodular Maximization over a Matroid via Non-Oblivious Local Search.* SIAM Journal on Computing, 43(2), 514–542.  
   - **Role in OptiCam:** Conceptually motivates bounded 1-swap local search refinement (`hybrid` / `kpi_hybrid`) beyond myopic greedy selection (OptiCam uses oblivious 1-swap search under a cardinality constraint rather than Filmus & Ward's non-oblivious potential for general matroids).

9. **Satopää, V., Albrecht, J., Irwin, D., & Raghavan, B. (2011).** *Finding a "Kneedle" in a Haystack: Detecting Knee Points in System Behavior.* 31st International Conference on Distributed Computing Systems Workshops (ICDCSW), IEEE, 166–171. [DOI](https://doi.org/10.1109/ICDCSW.2011.20)  
   - **Role in OptiCam:** Used to detect the empirical threshold curvature elbow (`τ_Red = 94%`) balancing Capex against uncovered Red blind area.

10. **Roache, P. J. (1994 / 1997).** *Perspective: A Method for Uniform Reporting of Grid Refinement Studies.* Journal of Fluids Engineering, 116(3), 405–413; and *Quantification of Uncertainty in Computational Fluid Dynamics*, Annual Review of Fluid Mechanics, 29, 123–160.  
    - **Role in OptiCam:** Used to bound spatial discretization convergence (`0.50 m → 0.25 m → 0.10 m`) in `Phase 3`.

11. **Lakens, D. (2017).** *Equivalence Tests: A Practical Primer for t Tests, Correlations, and Meta-Analyses.* Social Psychological and Personality Science, 8(4), 355–362.  
    - **Role in OptiCam:** Used for formal **TOST** (Two One-Sided Tests) statistical equivalence between `(5, 3, 1)` vs Nelder–Mead continuous weights (`±1.0 pp`) and `95%` vs `96%` threshold Min-$K$ (`±0.25` cameras).

12. **Saltelli, A., et al. (2010).** *Variance based sensitivity analysis of model output. Design and estimator for the total sensitivity index.* Computer Physics Communications, 181(2), 259–270.  
    - **Role in OptiCam:** Variance attribution (`W2` Sobol) isolating `F_recog` as the dominant $K=3$ bottleneck (`ST = 0.788`) relative to decay radii (`ST = 0.037–0.046`).

---

## 4. Retail Security Risk & Store Space Planning

13. **Clarke, R. V. (1999).** *Hot Products: Understanding, Anticipating and Reducing Demand for Stolen Goods.* Police Research Series Paper 112, Home Office, London.  
    - **Role in OptiCam:** Conceptual basis for both the shelf risk presets (`high = 4.5`, `standard = 3.0`, `bulky = 1.8`) and the expanded **16-category 6-axis CRAVED (`GOODS_CATALOG`)** stacked shelf-tier classification in [`craved.ts`](frontend/src/core/craved.ts).

14. **Saaty, T. L. (1980 / 2008).** *The Analytic Hierarchy Process.* McGraw-Hill (1980); *Decision making with the analytic hierarchy process*, Int. J. Services Sciences, 1(1), 83–98 (2008).  
    - **Role in OptiCam:** Grounds the `{1, 3, 5}` priority hierarchy (`CR = 0.0066 < 0.10`) in [`ahp_survey_kit.py`](paper_evaluation_2026-11-26/scripts/ahp_survey_kit.py).

---

## 5. Extended Literature & Standards (Related Work, Validation & Future Work)

15. **IEC 62676-4:2025 (Ed. 2.0)** — *Video surveillance systems for use in security applications — Part 4: Application guidelines.* International Electrotechnical Commission (Oct 2025).  
    - **Role in OptiCam:** Supersedes IEC 62676-4:2014 with a 7-tier OODPCVS scale elevating positive facial validation to `500 PPM`; referenced as a drop-in threshold preset for future OptiCam releases.

16. **ISO/IEC 29794-5:2025** — *Information technology — Biometric sample quality — Part 5: Face image data* (with OFIQ reference implementation). International Organization for Standardization / IEC (Apr 2025).  
    - **Role in OptiCam:** Standardizes head-pose (pitch/yaw/roll) face-image quality degradation, framing future tilt-penalty extensions beyond nominal horizontal PPM.

17. **Piza, E. L., Welsh, B. C., Farrington, D. P., & Thomas, A. L. (2019).** *CCTV surveillance for crime prevention: A 40-year systematic review with meta-analysis.* Criminology & Public Policy, 18(1), 135–159. [DOI](https://doi.org/10.1111/1745-9133.12419)  
    - **Role in OptiCam:** Empirically motivates targeted, identification-grade surveillance placement in Section 1.

18. **Kritter, J., Brévilliers, M., Lepagnot, J., & Idoumghar, L. (2019).** *On the optimal placement of cameras for surveillance and the underlying set cover problem.* Applied Soft Computing, 74, 133–153. [DOI](https://doi.org/10.1016/j.asoc.2018.10.025)  
    - **Role in OptiCam:** Frames Optimal Camera Placement (OCP) vs. NP-complete Set Cover (SCP) to contrast unconstrained set-cover camera inflation against OptiCam's budget-constrained submodular optimization.

19. **Malhotra, A., Singh, D., Dadlani, T., & Morales, L. Y. (2022).** *Optimizing Camera Placements for Overlapped Coverage with 3D Camera Projections.* Proc. IEEE International Conference on Robotics and Automation (ICRA 2022). [DOI](https://doi.org/10.48550/arXiv.2203.10479)  
    - **Role in OptiCam:** Positions OptiCam relative to 3D voxel-grid MILP overlapped retail ceiling placement.

20. **Chen, Z., Lai, Z., Song, C., Zhang, X., & Cheng, J. C. P. (2023).** *Smart camera placement for building surveillance using OpenBIM and an efficient Bi-level optimization approach.* Journal of Building Engineering, 77, 107257. [DOI](https://doi.org/10.1016/j.jobe.2023.107257)  
    - **Role in OptiCam:** Benchmarks OptiCam against modern 3D OpenBIM voxelization and bi-level genetic placement/orientation methods in Related Work.

21. **Smith, B. T. (2018).** *Understanding shoplifting of fast-moving consumer goods: An application of the CRAVED model.* Security Journal, 31(2), 428–450. [DOI](https://doi.org/10.1057/s41284-017-0108-z)  
    - **Role in OptiCam:** Provides empirical FMCG supermarket shrinkage validation supporting Clarke's CRAVED risk tiers in [`craved.ts`](frontend/src/core/craved.ts).

22. **Minoux, M. (1978).** *Accelerated greedy algorithms for maximizing submodular set functions.* In J. Stoer (Ed.), Optimization Techniques, Lecture Notes in Control and Information Sciences (LNCIS), Vol. 7, pp. 234–243, Springer. [DOI](https://doi.org/10.1007/BFb0006528)  
    - **Role in OptiCam:** Establishes Lazy Greedy (CELF) acceleration as a future scaling path for hypermarket layouts beyond `K = 100`.

23. **Chen, X., & Davis, J. (2008).** *An Occlusion Metric for Selecting Robust Camera Configurations.* Machine Vision and Applications, 19(4), 217–222. [DOI](https://doi.org/10.1007/s00138-007-0094-y)  
    - **Role in OptiCam:** Motivates probabilistic dynamic/self-occlusion metrics for future multi-view ($k$-coverage) shopper-occlusion modeling.
