# Tested results (iCRN)

## Model: qwen2.5:7b

```
runs/20261117-040235/results.json  model=qwen2.5:7b  chains=45

== Per scenario (mean over runs)
scenario  mode      n  retained   final  stale   prompt  recomp  merged  tests
moderate  none      3     0.825   0.657   0.71    28369    7863    3/3    2/3 
moderate  full      3     0.921   0.819   0.00    27787   13704    2/3    0/2 
moderate  hybrid    3     0.952   0.933   0.00    29093    8263    3/3    0/3 
moderate  lean      3     0.943   1.000   0.00    19448    8299    1/3    0/1 
moderate  lean2     3     0.973   0.944   0.00    19782    7165    1/3    0/1 
heavy     none      3     0.848   0.548   1.14    28177    7792    2/3    0/2 
heavy     full      3     0.837   0.594   0.00    28056   19002    2/3    0/2 
heavy     hybrid    3     0.905   0.921   0.00    35154   10037    1/3    0/1 
heavy     lean      3     0.927   0.889   0.00    19530    8644    2/3    1/2 
heavy     lean2     3     0.919   0.952   0.00    20606    8175    1/3    0/1 
churn     none      3     0.795   0.674   0.81    28914    8371    2/3    0/2 
churn     full      3     0.841   0.633   0.00    27934   13857    2/3    0/2 
churn     hybrid    3     0.921   0.944   0.00    30771    8964    2/3    0/2 
churn     lean      3     0.905   0.867   0.00    18582    7632    2/3    1/2 
churn     lean2     3     0.943   1.000   0.00    20906    8248    2/3    1/2 

== Overall across moderate, heavy, churn (mean +- standard error over chains)
mode      n        retained    final (lead)  stale   prompt  recomp  calls
none      9     0.823 +-0.036     0.626 +-0.058   0.89    28487    8009    7.0
full      9     0.866 +-0.026     0.682 +-0.080   0.00    27926   15521    7.0
hybrid    9     0.926 +-0.023     0.933 +-0.034   0.00    31673    9088    7.6
lean      9     0.925 +-0.012     0.919 +-0.047   0.00    19187    8192    7.0
lean2     9     0.945 +-0.009     0.966 +-0.023   0.00    20431    7862    7.0

== Paired against the regular system (same scenario and run, so the same modifier changes)
mode      n     retained diff        final diff  wins/ties/losses
full      9    +0.044  +-0.037    +0.056  +-0.057             5/1/3
hybrid    9    +0.104* +-0.037    +0.307* +-0.062             7/1/1
lean      9    +0.102* +-0.043    +0.292* +-0.092             7/0/2
lean2     9    +0.122* +-0.036    +0.339* +-0.064             7/1/1
   * = difference larger than 2 standard errors (paired)

== Retained per subagent (changing scenarios)
mode         planner  researcher       coder    reviewer        lead
none           0.867       0.811       0.878       0.849       0.626
full           0.889       0.870       0.882       0.930       0.682
hybrid         0.867       0.822       0.953       0.977       0.933
lean           0.867       0.778       0.965       0.991       0.919
lean2          0.800       0.864       1.000       0.992       0.966

== Most-dropped facts (share of subagent outputs missing them) and stale names mentioned
none     dropped: export_format 17%, button_label 16%, reads_via_storage 16%, has_test 14%
         stale: BUTTONS x5, nextTheme x1, handleAdd x1
full     dropped: export_format 16%, has_test 14%, registers_button 14%, uses_download_helper 11%
         stale: TASKBOX_BUTTONS x3, nextTheme x1
hybrid   dropped: reads_via_storage 21%, has_test 10%, export_format 3%, registers_button 3%
         stale: newNextTheme x3
lean     dropped: has_test 17%, export_format 10%, uses_download_helper 5%, registers_button 3%
         stale: newNextTheme x1
lean2    dropped: has_test 14%, reads_via_storage 5%, registers_button 3%, export_format 3%
         stale: handleAdd x1
```

## Model: qwen2.5:14b

```
runs/20261117-065537/results.json  model=qwen2.5:14b  chains=45

== Per scenario (mean over runs)
scenario  mode      n  retained   final  stale   prompt  recomp  merged  tests
moderate  none      3     0.782   0.656   1.33    27875    7423    2/3    1/2 
moderate  full      3     0.821   0.786   0.00    27833   13462    1/3    0/1 
moderate  hybrid    3     0.916   1.000   0.00    33165    9835    0/3    0/0 
moderate  lean      3     0.865   0.833   0.00    18271    7294    1/3    1/1 
moderate  lean2     3     0.875   1.000   0.00    19145    6575    1/3    0/1 
heavy     none      3     0.670   0.226   1.90    27901    7452    1/3    1/1 
heavy     full      3     0.800   0.670   0.00    27863   20485    0/3    0/0 
heavy     hybrid    3     0.873   0.974   0.00    34379    9870    1/3    0/1 
heavy     lean      3     0.835   0.833   0.00    18274    7311    0/3    0/0 
heavy     lean2     3     0.857   1.000   0.00    19332    6887    1/3    0/1 
churn     none      3     0.734   0.556   0.86    28888    8333    1/3    1/1 
churn     full      3     0.919   0.833   0.00    27384   17002    1/3    0/1 
churn     hybrid    3     0.895   0.867   0.00    31001    9183    1/3    1/1 
churn     lean      3     0.867   1.000   0.00    17830    7042    1/3    0/1 
churn     lean2     3     0.895   1.000   0.00    19991    7604    0/3    0/0 

== Overall across moderate, heavy, churn (mean +- standard error over chains)
mode      n        retained    final (lead)  stale   prompt  recomp  calls
none      9     0.729 +-0.049     0.479 +-0.113   1.37    28221    7736    7.0
full      9     0.847 +-0.023     0.763 +-0.071   0.00    27694   16983    7.0
hybrid    9     0.895 +-0.011     0.947 +-0.044   0.00    32849    9630    7.7
lean      9     0.855 +-0.017     0.889 +-0.073   0.00    18125    7216    7.0
lean2     9     0.876 +-0.008     1.000 +-0.000   0.00    19489    7022    7.0

== Paired against the regular system (same scenario and run, so the same modifier changes)
mode      n     retained diff        final diff  wins/ties/losses
full      9    +0.118* +-0.056    +0.284* +-0.123             6/1/2
hybrid    9    +0.166* +-0.046    +0.468* +-0.143             8/0/1
lean      9    +0.127* +-0.051    +0.410* +-0.138             7/0/2
lean2     9    +0.147* +-0.053    +0.521* +-0.113             8/0/1
   * = difference larger than 2 standard errors (paired)

== Retained per subagent (changing scenarios)
mode         planner  researcher       coder    reviewer        lead
none           0.667       0.819       0.820       0.748       0.479
full           0.600       0.692       0.972       0.964       0.763
hybrid         0.644       0.822       0.966       0.958       0.947
lean           0.644       0.517       0.969       1.000       0.889
lean2          0.667       0.508       1.000       0.978       1.000

== Most-dropped facts (share of subagent outputs missing them) and stale names mentioned
none     dropped: reads_via_storage 30%, button_label 27%, has_test 24%, export_format 24%
         stale: BUTTONS x9, loadTasks x3, nextTheme x2
full     dropped: reads_via_storage 29%, has_test 24%, uses_download_helper 14%, registers_button 6%
         stale: createTask x2
hybrid   dropped: reads_via_storage 22%, has_test 19%, export_format 3%, uses_download_helper 3%
         stale: createTask x4
lean     dropped: reads_via_storage 30%, has_test 29%, export_format 8%, uses_download_helper 3%
         stale: none
lean2    dropped: has_test 29%, reads_via_storage 21%, export_format 13%, registers_button 2%
         stale: none
```


# Rerun with all eight modes (Runpod A40, 2026-11-30)

iCRN was down, so both models were rerun on a rented NVIDIA A40 with `STEPS="1 4" bash scripts/cloudlab_run.sh`: JavaScript task, moderate/heavy/churn, 3 runs each, s = 0, now including the restart, interval and commit baselines. Raw folders (git-ignored): `runs/20261130-181058` (7B) and `runs/20261130-192424` (14B).

Mean final (lead) retained over the 9 runs per mode, paired against `none` on the same change sequence (* = gain larger than 2 standard errors):

| mode | 7B final | 7B vs none (W/T/L) | 7B prompt | 7B recomp | 14B final | 14B vs none (W/T/L) | 14B prompt | 14B recomp |
|---|---|---|---|---|---|---|---|---|
| none | 0.73 | – | 28.6k | 8.1k | 0.60 | – | 28.8k | 8.3k |
| full | 0.83 | +0.11 (5/3/1) | 28.2k | 13.8k | 0.87 | +0.27* (6/1/2) | 28.7k | 16.3k |
| hybrid | 0.93 | +0.21* (7/2/0) | 30.0k | 8.3k | 0.96 | +0.36* (8/0/1) | 31.8k | 9.3k |
| lean | 0.96 | +0.23* (7/2/0) | 18.4k | 7.5k | 0.98 | +0.38* (8/0/1) | 17.4k | 6.6k |
| lean2 | 0.92 | +0.20* (7/2/0) | 20.0k | 7.4k | 0.80 | +0.20 (6/1/2) | 19.3k | 6.9k |
| restart | 0.84 | +0.12* (5/3/1) | 35.6k | 10.4k | 0.78 | +0.18* (7/1/1) | 42.9k | 13.3k |
| interval | 0.96 | +0.23* (7/1/1) | 28.1k | 7.6k | 0.92 | +0.32* (8/0/1) | 29.0k | 8.4k |
| commit | 0.92 | +0.19* (8/0/1) | 29.0k | 8.4k | 0.93 | +0.33* (8/1/0) | 29.3k | 8.6k |

Note: lean2 dropped from 0.97 / 1.00 in the iCRN run to 0.92 / 0.80 here, and on 14B none of its 9 runs produced a PR at all (the lead committed no files), which needs a look.

## Per-scenario tables from the run logs

### qwen2.5:7b

```
scenario  mode     retained  final staleness refreshes prompt tok recomputed  merged tests ok
moderate  none         0.81   0.70      1.05       0.0      28050       7650    100%       0%
moderate  full         0.94   0.93      0.00       0.0      28385      11336    100%     100%
moderate  hybrid       0.94   0.87      0.00       0.3      28360       7630    100%      67%
moderate  lean         0.94   0.87      0.00       0.7      19228       8078     67%       0%
moderate  lean2        0.93   0.87      0.00       0.7      20235       7469    100%      33%
moderate  restart      0.96   0.93      0.00       0.3      30159       8566    100%       0%
moderate  interval     0.96   1.00      0.00       3.0      28383       7847    100%       0%
moderate  commit       0.93   1.00      0.00       1.0      28598       8012    100%      33%
heavy     none         0.88   0.77      0.67       0.0      28649       8255     67%      33%
heavy     full         0.86   0.71      0.00       0.0      28226      16648     33%       0%
heavy     hybrid       0.94   1.00      0.00       1.7      31230       8502     67%      33%
heavy     lean         0.93   1.00      0.00       2.0      18037       7280     67%       0%
heavy     lean2        0.88   0.89      0.00       2.0      19841       7511     33%      33%
heavy     restart      0.83   0.82      0.71       0.7      31236       9534     33%       0%
heavy     interval     0.92   0.88      0.24       3.0      28122       7613     67%       0%
heavy     commit       0.94   0.94      0.00       2.3      28760       8275     33%       0%
churn     none         0.85   0.71      0.62       0.0      29035       8513     67%       0%
churn     full         0.92   0.86      0.00       0.0      27877      13336     67%       0%
churn     hybrid       0.95   0.93      0.00       1.7      30450       8669     67%       0%
churn     lean         0.90   1.00      0.00       1.0      18073       7104     67%      33%
churn     lean2        0.96   1.00      0.00       1.3      19840       7321     67%       0%
churn     restart      0.84   0.77      0.46       1.3      45390      13154     67%       0%
churn     interval     0.90   1.00      0.05       3.0      27836       7410     67%       0%
churn     commit       0.88   0.81      0.00       2.0      29762       8947     67%      67%
```

### qwen2.5:14b

```
scenario  mode     retained  final staleness refreshes prompt tok recomputed  merged tests ok
moderate  none         0.79   0.47      0.81       0.0      28661       8174     67%      67%
moderate  full         0.91   1.00      0.00       0.0      28890      14368     67%      33%
moderate  hybrid       0.95   1.00      0.00       1.3      31185       9138     33%      33%
moderate  lean         0.86   1.00      0.00       1.0      17772       6745       -        -
moderate  lean2        0.89   0.84      0.00       1.0      19215       6676       -        -
moderate  restart      0.83   0.81      0.14       1.3      36745      12584     33%       0%
moderate  interval     0.93   0.93      0.10       3.0      28184       7690     33%      33%
moderate  commit       0.93   1.00      0.00       2.3      29556       8859      0%        -
heavy     none         0.81   0.64      0.90       0.0      28383       7884     33%      33%
heavy     full         0.79   0.84      0.00       0.0      28957      18539      0%        -
heavy     hybrid       0.90   1.00      0.00       2.0      32907       9853      0%        -
heavy     lean         0.86   1.00      0.00       1.7      17805       6980     33%      33%
heavy     lean2        0.88   0.76      0.00       2.3      19636       7303       -        -
heavy     restart      0.80   0.70      0.40       2.0      54959      15811      0%        -
heavy     interval     0.85   0.97      0.29       3.0      30056       9203       -        -
heavy     commit       0.83   0.79      0.00       3.3      29225       8698       -        -
churn     none         0.79   0.69      0.67       0.0      29238       8708     67%      33%
churn     full         0.91   0.76      0.00       0.0      28274      15854     33%      33%
churn     hybrid       0.90   0.87      0.00       1.0      31243       9019     33%       0%
churn     lean         0.86   0.93      0.00       1.3      16690       5998     33%      33%
churn     lean2        0.85   0.80      0.00       1.0      19019       6665       -        -
churn     restart      0.83   0.81      0.21       1.0      36857      11643     67%      33%
churn     interval     0.90   0.87      0.00       3.0      28770       8270     67%      67%
churn     commit       0.89   1.00      0.00       2.3      29123       8292     67%       0%
```
