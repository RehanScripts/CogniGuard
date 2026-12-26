# HMOG Behavioral Feature Set — EDA Report

Aggregate analysis of the real HMOG data, which is not in this repository. Source: `hmog_features.csv` (session-level behavioral features extracted from the full HMOG dataset). No model is trained or labeled in this report.

## 1. Dataset Summary

- Rows (sessions): **2398**
- Columns: **43**
- Subjects (users): **100**
- Sessions per subject: min **23**, max **24**, mean **24.0**
- Gesture scenario counts (1=Sit, 2=Walk): {1.0: 1199, 2.0: 1199}

### Descriptive statistics (behavioral features)

| feature                       |   count |            mean |             std |            min |            25% |            50% |            75% |              max |
|:------------------------------|--------:|----------------:|----------------:|---------------:|---------------:|---------------:|---------------:|-----------------:|
| session_duration_sec          |    2398 |   514.298       |   243.98        |   42.118       |   350.118      |   473.716      |   629.275      |   2248.18        |
| touch_pressure_avg            |    2398 |     1           |     0           |    1           |     1          |     1          |     1          |      1           |
| touch_pressure_std            |    2398 |     0           |     0           |    0           |     0          |     0          |     0          |      0           |
| touch_area_avg                |    2398 |     0.0253398   |     0.00235739  |    0.0192124   |     0.0236164  |     0.0250908  |     0.0267969  |      0.0368686   |
| touch_area_std                |    2398 |     0.002897    |     0.00135387  |    0.00115961  |     0.00218716 |     0.00254759 |     0.00314087 |      0.0336938   |
| touch_event_rate_hz           |    2398 |    11.4133      |    11.8271      |    0.0153339   |     0.316675   |     6.54623    |    21.5943     |     46.9698      |
| touch_inter_event_time_avg_ms |    2398 |  2919.11        |  5943.99        |   20.3268      |    44.8409     |   142.441      |  2727.82       |  44754.1         |
| touch_inter_event_time_std_ms |    2398 | 10827.1         | 18845.2         |    9.76035     |   338.62       |  1489.99       | 13869.7        | 135509           |
| multitouch_ratio              |    2398 |     0.190906    |     0.283434    |    0           |     0          |     0          |     0.485573   |      0.927368    |
| touch_event_count             |    2398 |  4727.43        |  5079.08        |   10           |   209.75       |  2759          |  7761.25       |  31448           |
| swipe_velocity_norm           |    2208 |   980.076       |   612.994       |  132.006       |   571.383      |   828.235      |  1214.2        |   6317.97        |
| swipe_velocity_std            |    2208 |   985.023       |   814.642       |    4.81144     |   433.233      |   745.243      |  1247.74       |   6238.19        |
| swipe_angle_dev               |    2208 |     1.21585     |     0.517865    |    0.00597025  |     0.84457    |     1.19495    |     1.58613    |      2.79073     |
| swipe_length_avg              |    2208 |   297.253       |   180.661       |    8.544       |   143.521      |   318.268      |   436.803      |    953.982       |
| swipe_length_std              |    2208 |   151.412       |    91.8287      |    0           |    91.3764     |   155.269      |   206.01       |    691.998       |
| swipe_duration_avg_ms         |    2208 |   669.026       |   791.016       |   52.5455      |   146.376      |   503.486      |   762.06       |   9607.53        |
| swipe_duration_std_ms         |    2208 |   605.665       |  1020.16        |    0           |    54.5598     |   305.931      |   641.208      |  10678.9         |
| swipe_count                   |    2398 |    45.7777      |    49.522       |    0           |    11          |    29.5        |    63          |    319           |
| tap_duration_avg_ms           |    2398 |   397.541       |  2423.66        |   45           |    85.5714     |   101.667      |   122.958      |  68186.9         |
| tap_duration_std_ms           |    2394 |   854.224       |  6372.24        |    0           |    16.9108     |    24.5568     |    40.3193     | 185544           |
| tap_count                     |    2398 |   390.69        |   557.001       |    1           |     6          |    10          |   954.75       |   3509           |
| tap_pressure_avg              |    2398 |     1           |     0           |    1           |     1          |     1          |     1          |      1           |
| scroll_speed_avg              |    2354 |   483.556       |   349.161       |    0.0250034   |   203.372      |   395.332      |   702.824      |   3991.57        |
| scroll_speed_std              |    2338 |   650.873       |   454.507       |    0.00511485  |   323.468      |   599.376      |   885.253      |   9291.6         |
| scroll_event_count            |    2398 |  1747.63        |  1905.05        |    0           |    83.25       |  1209          |  2813.25       |  12322           |
| acceleration_mean             |    2392 |     9.49709     |     0.414366    |    8.47129     |     9.21579    |     9.42667    |     9.83058    |     10.3913      |
| acceleration_std              |    2392 |     0.453563    |     0.27706     |    0.0286383   |     0.23508    |     0.377001   |     0.611798   |      1.45806     |
| acceleration_variance         |    2392 |     0.282449    |     0.342375    |    0.000820152 |     0.0552627  |     0.14213    |     0.374296   |      2.12594     |
| jerk_mean                     |    2392 |    12.1252      |     6.5509      |    1.49011     |     6.79398    |    10.7955     |    15.9197     |     37.1268      |
| jerk_std                      |    2392 |    20.6174      |     9.55022     |    3.66445     |    13.2376     |    18.9758     |    26.007      |     56.6002      |
| accel_sample_count            |    2398 | 51470.2         | 24489.6         |    0           | 35196.5        | 47626          | 62943.5        | 224518           |
| orientation_entropy           |    2392 |     0.0335653   |     0.135078    |   -0           |    -0          |    -0          |     0          |      1.36628     |
| orientation_change_rate       |    2392 |     7.21706e-06 |     2.32135e-05 |    0           |     0          |     0          |     0          |      0.000401606 |
| gyro_mean                     |    2398 |     0.259803    |     0.156801    |    0.0296769   |     0.111076   |     0.23665    |     0.383959   |      0.698046    |
| gyro_std                      |    2398 |     0.218135    |     0.0887064   |    0.0274734   |     0.151462   |     0.216319   |     0.277377   |      0.639774    |
| gyro_variance                 |    2398 |     0.0554483   |     0.0430876   |    0.00075479  |     0.0229408  |     0.0467937  |     0.0769378  |      0.409311    |
| gyro_sample_count             |    2398 | 51575.4         | 24368.8         | 4827           | 35266.8        | 47647.5        | 62945.2        | 224582           |

## 2. Missing Value Analysis

Missing values arise legitimately when a sensor/gesture stream had too few raw events in a session to compute a stable statistic (e.g. a session with no swipes yields NaN swipe features) — these are preserved as true missing values, never silently zero-filled.

| feature                 |   missing_count |   missing_pct |
|:------------------------|----------------:|--------------:|
| swipe_velocity_norm     |             190 |          7.92 |
| swipe_velocity_std      |             190 |          7.92 |
| swipe_angle_dev         |             190 |          7.92 |
| swipe_length_avg        |             190 |          7.92 |
| swipe_length_std        |             190 |          7.92 |
| swipe_duration_avg_ms   |             190 |          7.92 |
| swipe_duration_std_ms   |             190 |          7.92 |
| scroll_speed_std        |              60 |          2.5  |
| scroll_speed_avg        |              44 |          1.83 |
| acceleration_mean       |               6 |          0.25 |
| jerk_std                |               6 |          0.25 |
| acceleration_std        |               6 |          0.25 |
| acceleration_variance   |               6 |          0.25 |
| jerk_mean               |               6 |          0.25 |
| orientation_change_rate |               6 |          0.25 |
| orientation_entropy     |               6 |          0.25 |
| orientation_dominant    |               6 |          0.25 |
| tap_duration_std_ms     |               4 |          0.17 |

## 3. Duplicate Analysis

- Exact duplicate rows: **0**
- Duplicate (subject_id, session_id) keys: **0**

## 4. Feature Distributions


## 5. Outlier Analysis (IQR method, 1.5×IQR fences)

| feature                       |   n_outliers |   outlier_pct |      lower_bound |     upper_bound |
|:------------------------------|-------------:|--------------:|-----------------:|----------------:|
| touch_inter_event_time_avg_ms |          399 |         16.64 |  -3979.63        |   6752.3        |
| orientation_entropy           |          376 |         15.72 |     -0           |      0          |
| orientation_change_rate       |          376 |         15.72 |      0           |      0          |
| tap_duration_std_ms           |          299 |         12.49 |    -18.202       |     75.432      |
| touch_inter_event_time_std_ms |          292 |         12.18 | -19958           |  34166.4        |
| swipe_duration_std_ms         |          219 |          9.92 |   -825.412       |   1521.18       |
| tap_duration_avg_ms           |          199 |          8.3  |     29.4911      |    179.039      |
| touch_area_std                |          194 |          8.09 |      0.000756582 |      0.00457144 |
| acceleration_variance         |          191 |          7.98 |     -0.423288    |      0.852847   |
| swipe_duration_avg_ms         |          166 |          7.52 |   -777.148       |   1685.58       |
| swipe_velocity_std            |          138 |          6.25 |   -788.53        |   2469.5        |
| swipe_velocity_norm           |          106 |          4.8  |   -392.843       |   2178.43       |
| swipe_count                   |          111 |          4.63 |    -67           |    141          |
| gyro_sample_count             |           80 |          3.34 |  -6251           | 104463          |
| accel_sample_count            |           79 |          3.29 |  -6424           | 104564          |
| session_duration_sec          |           76 |          3.17 |    -68.617       |   1048.01       |
| gyro_variance                 |           57 |          2.38 |     -0.0580546   |      0.157933   |
| scroll_event_count            |           49 |          2.04 |  -4011.75        |   6908.25       |
| jerk_mean                     |           43 |          1.8  |     -6.89462     |     29.6083     |
| jerk_std                      |           42 |          1.76 |     -5.91632     |     45.1609     |
| scroll_speed_std              |           40 |          1.71 |   -519.209       |   1727.93       |
| acceleration_std              |           40 |          1.67 |     -0.329996    |      1.17687    |
| swipe_length_std              |           27 |          1.22 |    -80.5746      |    377.961      |
| touch_area_avg                |           29 |          1.21 |      0.0188456   |      0.0315677  |
| touch_event_count             |           29 |          1.21 | -11117.5         |  19088.5        |
| scroll_speed_avg              |           26 |          1.1  |   -545.806       |   1452          |
| gyro_std                      |           14 |          0.58 |     -0.0374092   |      0.466248   |
| swipe_angle_dev               |            9 |          0.41 |     -0.267772    |      2.69847    |
| tap_count                     |            4 |          0.17 |  -1417.12        |   2377.88       |
| swipe_length_avg              |            2 |          0.09 |   -296.402       |    876.726      |
| touch_pressure_std            |            0 |          0    |      0           |      0          |
| touch_pressure_avg            |            0 |          0    |      1           |      1          |
| touch_event_rate_hz           |            0 |          0    |    -31.5998      |     53.5108     |
| multitouch_ratio              |            0 |          0    |     -0.728359    |      1.21393    |
| tap_pressure_avg              |            0 |          0    |      1           |      1          |
| acceleration_mean             |            0 |          0    |      8.29361     |     10.7528     |
| gyro_mean                     |            0 |          0    |     -0.298248    |      0.793283   |


## 6. Correlation Analysis


### Highly correlated feature pairs (|r| ≥ 0.9)

| feature_a                     | feature_b                     |   correlation |
|:------------------------------|:------------------------------|--------------:|
| session_duration_sec          | gyro_sample_count             |        0.9992 |
| accel_sample_count            | gyro_sample_count             |        0.9952 |
| session_duration_sec          | accel_sample_count            |        0.9944 |
| tap_duration_avg_ms           | tap_duration_std_ms           |        0.9874 |
| touch_inter_event_time_avg_ms | touch_inter_event_time_std_ms |        0.9739 |
| gyro_std                      | gyro_variance                 |        0.9659 |
| acceleration_std              | acceleration_variance         |        0.9634 |
| jerk_mean                     | jerk_std                      |        0.9535 |
| swipe_duration_avg_ms         | swipe_duration_std_ms         |        0.9209 |

## 7. Variance Analysis

Lowest-variance features first (candidates for removal as near-constant):

| feature                       |         variance |   coefficient_of_variation |   n_unique | is_constant   |
|:------------------------------|-----------------:|---------------------------:|-----------:|:--------------|
| touch_pressure_avg            |      0           |                  0         |          1 | True          |
| touch_pressure_std            |      0           |                nan         |          1 | True          |
| tap_pressure_avg              |      0           |                  0         |          1 | True          |
| orientation_change_rate       |      5.38867e-10 |                  3.21648   |        376 | False         |
| touch_area_std                |      1.83295e-06 |                  0.467333  |       2396 | False         |
| touch_area_avg                |      5.55727e-06 |                  0.093031  |       2374 | False         |
| gyro_variance                 |      0.00185654  |                  0.777078  |       2398 | False         |
| gyro_std                      |      0.00786883  |                  0.406659  |       2398 | False         |
| orientation_entropy           |      0.0182461   |                  4.02434   |        377 | False         |
| gyro_mean                     |      0.0245865   |                  0.603537  |       2398 | False         |
| acceleration_std              |      0.0767622   |                  0.610852  |       2392 | False         |
| multitouch_ratio              |      0.0803347   |                  1.48468   |        970 | False         |
| acceleration_variance         |      0.117221    |                  1.21216   |       2392 | False         |
| acceleration_mean             |      0.171699    |                  0.0436308 |       2392 | False         |
| swipe_angle_dev               |      0.268184    |                  0.425928  |       2208 | False         |
| jerk_mean                     |     42.9143      |                  0.540272  |       2392 | False         |
| jerk_std                      |     91.2066      |                  0.463212  |       2392 | False         |
| touch_event_rate_hz           |    139.881       |                  1.03625   |       2398 | False         |
| swipe_count                   |   2452.43        |                  1.08179   |        193 | False         |
| swipe_length_std              |   8432.51        |                  0.606483  |       2207 | False         |
| swipe_length_avg              |  32638.3         |                  0.607768  |       2208 | False         |
| session_duration_sec          |  59526.1         |                  0.474394  |       2394 | False         |
| scroll_speed_avg              | 121913           |                  0.722069  |       2354 | False         |
| scroll_speed_std              | 206576           |                  0.698303  |       2338 | False         |
| tap_count                     | 310250           |                  1.42569   |        604 | False         |
| swipe_velocity_norm           | 375762           |                  0.625456  |       2207 | False         |
| swipe_duration_avg_ms         | 625706           |                  1.18234   |       2165 | False         |
| swipe_velocity_std            | 663641           |                  0.827028  |       2208 | False         |
| swipe_duration_std_ms         |      1.04072e+06 |                  1.68436   |       2196 | False         |
| scroll_event_count            |      3.62922e+06 |                  1.09008   |       1589 | False         |
| tap_duration_avg_ms           |      5.87414e+06 |                  6.09663   |       2034 | False         |
| touch_event_count             |      2.57971e+07 |                  1.07439   |       1840 | False         |
| touch_inter_event_time_avg_ms |      3.5331e+07  |                  2.03623   |       2398 | False         |
| tap_duration_std_ms           |      4.06054e+07 |                  7.45968   |       2355 | False         |
| touch_inter_event_time_std_ms |      3.55141e+08 |                  1.74055   |       2398 | False         |
| gyro_sample_count             |      5.93839e+08 |                  0.472489  |       2362 | False         |
| accel_sample_count            |      5.99739e+08 |                  0.475801  |       2352 | False         |

## 8. User Separability Analysis

One-way ANOVA F-statistic per feature, grouping sessions by `subject_id`. A high F-statistic means between-user variance dominates within-user variance — i.e. the feature reliably distinguishes one user's behavioral baseline from another's, which is the property an Isolation Forest per-user model depends on.

| feature                       |   f_statistic |        p_value |
|:------------------------------|--------------:|---------------:|
| acceleration_mean             |     30.256    |   0            |
| touch_area_avg                |     22.0207   |   7.63059e-262 |
| accel_sample_count            |     11.5974   |   4.14686e-139 |
| gyro_sample_count             |     11.4684   |   2.05567e-137 |
| session_duration_sec          |     11.2707   |   8.33841e-135 |
| jerk_std                      |     10.6551   |   1.49795e-126 |
| jerk_mean                     |      9.47099  |   1.56715e-110 |
| gyro_std                      |      8.28219  |   3.91627e-94  |
| acceleration_variance         |      7.97665  |   8.17059e-90  |
| gyro_variance                 |      7.8209   |   1.15574e-87  |
| acceleration_std              |      6.60323  |   2.25857e-70  |
| swipe_length_std              |      5.19774  |   9.20971e-50  |
| swipe_length_avg              |      4.87723  |   2.87546e-45  |
| swipe_velocity_norm           |      4.83468  |   1.13299e-44  |
| orientation_change_rate       |      4.56041  |   3.08827e-41  |
| gyro_mean                     |      4.12928  |   3.42842e-35  |
| swipe_duration_std_ms         |      4.05255  |   8.14214e-34  |
| touch_area_std                |      3.93022  |   2.00159e-32  |
| swipe_count                   |      3.70766  |   2.31189e-29  |
| swipe_duration_avg_ms         |      3.67247  |   1.21711e-28  |
| touch_inter_event_time_std_ms |      3.31188  |   5.10323e-24  |
| swipe_angle_dev               |      3.28535  |   1.73912e-23  |
| orientation_entropy           |      3.24764  |   3.67269e-23  |
| touch_inter_event_time_avg_ms |      3.12602  |   1.44238e-21  |
| swipe_velocity_std            |      3.08153  |   7.77103e-21  |
| touch_event_count             |      2.99202  |   7.89889e-20  |
| scroll_event_count            |      2.94857  |   2.85456e-19  |
| scroll_speed_avg              |      2.94642  |   3.25222e-19  |
| scroll_speed_std              |      2.14168  |   1.30363e-09  |
| touch_event_rate_hz           |      1.63831  |   0.000101114  |
| tap_duration_std_ms           |      1.21017  |   0.0812377    |
| tap_duration_avg_ms           |      1.15855  |   0.139906     |
| multitouch_ratio              |      0.737957 |   0.974653     |
| tap_count                     |      0.48541  |   0.999995     |
| touch_pressure_avg            |    nan        | nan            |
| touch_pressure_std            |    nan        | nan            |
| tap_pressure_avg              |    nan        | nan            |

