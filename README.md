# ctxdrift: dynamic context synchronization for software-engineering multi-agent systems

# TO FILL THIS PORTION

# 1. Setup (once)
`git clone https://github.com/Simra-F/synchronization.git && cd synchronization`
`bash scripts/setup.sh`
`export PATH="$HOME/.local/bin:$HOME/.local/node/bin:$HOME/.local/jdk/bin:$PATH"`

You need to create individual GitHub repos for all 4 languages with 
`bash scripts/create_sandboxes.sh`,
 but only for live GitHub runs (`--github)`; the main experiment above doesn't need them.

# 2. Main experiment (all 4 languages)
```for t in javascript python java cpp; do
  python3 -u -m ctxdrift.run_experiment --task $t --mas-model qwen2.5:7b --runs 3 --s 0 --t-max -1 \
    `--modes none,full,hybrid,lean2 --scenarios moderate,heavy,churn,review > exp_$t.log 2>&1
done```

# 3. Results
`python3 statistics/analyze.py runs/<timestamp>`
