# How a run starts, saves and stops the test VM

Plan for the code that is still to be written. Limits per run, set by the owner on 26 December: 1 hour and $1, whichever comes first. A run is all starts of the VM for one pass together. Targets, not limits: under 5 minutes and under $0.10.

> That all starts of one run count together was added by an assistant (B33 in behaviors.md); the owner set the limit per run.

1. **Before a start,** the computer adds up the time and money of the run's earlier starts. It refuses a start with too little left, and otherwise gives the VM the seconds that remain, less the 150 seconds that a stop may take.
2. **After the start,** the first command writes those seconds to `/run/ptm/life` (creating the folder if needed). The VM can only shorten its own limit this way.
3. **A test command** runs as `ptm`, as one service named `ptm-cmd-<id>`, started with `--collect` so that nothing of it is left behind. The rules that end it as a whole and keep it from the VM's AWS permissions come from the setup script and hold for every service of that name. Its own time limit ends 3 minutes before the VM's life does, counting the shorter life of a large machine, so its finished results can still be saved. A stuck single test ends earlier, by the limit measured for that test.
4. **When the command ends, passed, failed or stopped,** a second service named `ptm-cmd-<id>-save` is started by the VM itself (`OnSuccess` and `OnFailure` of the first), resets the stuck clock, copies the results to the bucket, checks that they arrived, and switches the VM off. It does this on the VM, so it does not need the computer or the connection. It runs as root and needs the VM's AWS permissions, so it alone is started with `IPAddressAllow=169.254.169.254`.
5. **If the copy fails,** it is repeated for at most 5 minutes (`RuntimeMaxSec=300`). Then the VM is switched off whatever the result (`ExecStopPost`). The files stay on the VM's disk, and the next start copies them first.
6. **If the saving service itself dies,** the idle limit switches the VM off 5 minutes after the command ended.
7. **If the command itself is stuck,** using under 1% of one processor for 10 minutes, the VM's own timer switches it off. A stuck command that keeps polling uses more, and ends by its own time limit. So no run goes to the VM whose limit for one mutant is over 9 minutes: a hanging mutant must end by its own limit first, or it would never get a result.
8. **The computer** follows the command by its status file. If the VM does not answer for 5 minutes, it asks AWS to stop it and says so if that fails. The VM's own timer does not depend on this.
9. **The next step of the run** starts the VM again and does only what has no saved result. How long a start takes is measured in the first trial.

Every finished mutant's result is saved while the command runs, so a cut-off run loses at most the mutants in progress.
