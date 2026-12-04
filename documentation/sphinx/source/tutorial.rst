========
Tutorial
========

This tutorial presumes that you have installed QMI as described in the :doc:`installation` section.
To check if this is the case, start your favorite Python 3 interpreter and type ``import qmi``.
If this works, you're ready to go.

Hello QMI!
----------

To start using QMI, the first steps are to import the :mod:`qmi` package, and next, call :py:func:`qmi.start() <qmi.core.context_singleton.start>` with a string argument that specifies our local *QMI context name*.
The QMI context name allows other QMI programs to contact us, and to communicate with locally held instances of things like instruments and tasks that our context manages.
More on that later.

>>> import qmi
>>> qmi.start("hello_world", config_file=None)

The second argument to ``qmi.start()`` is the path to the QMI configuration file.
The first examples in this tutorial do not require a configuration file, so we specify ``None`` to indicate that no
configuration file should be used. The second argument is optional, so it can also be left out in the first examples.

The :py:func:`qmi.start() <qmi.core.context_singleton.start>` call creates a QMI Context instance that manages all
QMI-related resources. A Python process that uses QMI functionality has a single, global QMI Context.
If needed, it can be obtained directly via the :py:func:`qmi.context() <qmi.core.context_singleton.context>` call:

>>> qmi.context()
QMI_context(name='hello_world')

When a QMI context is is created, it will (optionally) read a configuration file.
It will then start a network thread in the background that allows interaction with the context from the outside world, if needed.

To end our time as a QMI-aware process, we should call :py:func:`qmi.stop() <qmi.core.context_singleton.stop>` prior to leaving Python:

>>> qmi.stop()

This allows the QMI context to stop the network connections and threads that it manages in a controlled way.

If we don't call ``qmi.stop()`` explicitly and quit Python (or a script crashes), the orderly shutdown will still be performed
as much as possible, while generating a warning message. However, an explicit close is preferable, so get it is a good habit to
include it as a final statement in your QMI scripts.

You can now exit your interactive Python session.

Controlling a QMI instrument
----------------------------

We will now show how you can use QMI to control an instrument.
For this, start a fresh Python interpreter session and start QMI:

>>> import qmi
>>> qmi.start("nsg_demo", None)

The next thing we will do is to make a so-called *QMI instrument*.
To keep this tutorial independent from the equipment you have in your lab, we will use a 'fake' measurement instrument that is included in QMI for testing purposes: a software-simulated noisy sine generator.

To make an instance of this instrument, execute the following code:

>>> from qmi.instruments.dummy.noisy_sine_generator import NoisySineGenerator
>>> nsg = qmi.make_instrument("nsg", NoisySineGenerator)

The :py:func:`qmi.make_instrument() <qmi.core.context_singleton.make_instrument>` call instructs the default context to instantiate an instrument with name *nsg* and of type :py:class:`NoisySineGenerator <qmi.instruments.dummy.noisy_sine_generator.NoisySineGenerator>`.

It is a useful convention to assign the result of the ``make_instrument()`` function to a variable with the same name as the instrument itself, as we do here.

The instrument instance itself is owned and managed by the default context; we receive a *proxy* to the NoisySineGenerator instrument, rather than a reference to the instrument itself:

>>> nsg
<rpc proxy for nsg_demo.nsg (qmi.instruments.dummy.noisy_sine_generator.NoisySineGenerator)>

In QMI, it is rare to deal with instruments directly. We mostly deal with them through proxy objects that act as a references to an actual instrument
owned by some QMI context. The advantage of this is that it is possible to have a proxy to an instrument that lives in a different QMI process,
perhaps even running on a different computer in the network - and we can use such a remote instrument as if it were local, which is pretty useful.
Thus, by using proxies to talk to instruments, QMI achieves *network transparency*.

We can look at the documentation of the Proxy instance:

>>> help(nsg)

This prints the docstring of the NoisySineGenerator class.
It also shows a listing of all RPC methods, signals, class constants and class properties of the proxy instance::

    Help on QMI_RpcProxy in module qmi.core.rpc:                                                             

    <rpc proxy for help.nsg (qmi.instruments.dummy.noisy_sine_generator.NoisySineGenerator)>
        Simulated instrument, useful for testing.

        Attributes:
            max_frequency: Maximum allowed frequency that can be set.
            max_amplitude: Maximum allowed amplitude that can be set.
            max_wait:      Maximum wait time duration.
            max_noise:     Maximum noise level that can be set. By default the same as max amplitude.        


        RPC methods:
        - close() -> None
        - get_amplitude() -> float
        - get_frequency() -> float
        - get_name() -> str
        - get_noise() -> float
        - get_sample() -> float                                                                            
        - get_signals() -> list[qmi.core.pubsub.SignalDescription]
        - is_open() -> bool
        - open() -> None
        - set_amplitude(value: float) -> None
        - set_frequency(value: float) -> None
        - set_noise(value: float) -> None
        - wait(duration: float) -> None

        QMI signals:

        RPC Constants:
        - max_noise: float = 1000.0

        RPC Properties:
        - max_frequency: float = 1000000.0
        - max_amplitude: float = 1000.0
        - max_wait: float = 10.0


Using RPC Properties
^^^^^^^^^^^^^^^^^^^^

From the docstring printed out you can see that there are four class attributes present: `max_frequency`, `max_amplitude`, `max_noise` and `max_wait`. Three of these are listed under "RPC Properties", while `max_noise` is listed under "RPC Constants".
These attributes are used in the class to limit the different `set` functions and the `wait` function to a maximum possible settable value. The maximum values defined as "RPC Properties" are modifiable from the proxy, while the "RPC Constants" are not.
So, using the usual way of adjusting class variables, the three attributes can be given new values, f.ex.:

>>> nsg.max_amplitude
    1000.0
>>> nsg.max_amplitude = 500.0
>>> nsg.max_amplitude
    500.0

Note that to change the value, *the same value type must be used*. Trying to set the `max_amplitude` with an integer value (like `500`) will lead to an exception.
Also, trying to set a class attribute that is not an RPC property nor an RPC constant, will lead to an error:

>>> nsg.min_noise = 0.0
    Traceback (most recent call last):
    File "<stdin>", line 1, in <module>
        nsg.min_noise = 0.0
        ^^^^^^^^^^^^^
    File ".\qmi\core\rpc.py", line 934, in __setattr__
        raise AttributeError("Not allowed to set new attributes on a proxy class.")
    AttributeError: Not allowed to set new attributes on a proxy class.

Viewing RPC Constants
^^^^^^^^^^^^^^^^^^^^^

Class attributes that are listed under "RPC Constants" can be viewed via the proxy, just like the RPC properties:

>>> nsg.max_noise
    1000.0

But, unlike the RPC properties, the RPC constants cannot be changed from the proxy. Trying to give `max_noise` a new value,
even of the same value type, will lead to an error:

>>> nsg.max_noise = 20.0
    Traceback (most recent call last):
    File "<stdin>", line 1, in <module>
        nsg.max_noise = 20.0
        ^^^^^^^^^^^^^
    File ".\qmi\core\rpc.py", line 916, in __setattr__
        raise AttributeError("Not allowed to modify an RPC constant value in proxy class.")
    AttributeError: Not allowed to modify an RPC constant value in proxy class.

In an RPC object class, the RPC constants are declared with a `_rpc_constants` class attribute holding a set of attribute
names, similarly as the RPC properties are declared with `_rpc_properties`. For the ``NoisySineGenerator`` this is::

    class NoisySineGenerator(QMI_Instrument):

        _rpc_constants = {"max_noise"}
        _rpc_properties = {"max_frequency", "max_amplitude", "max_wait"}

A class attribute name can be declared either as an RPC constant or as an RPC property, but not as both.


Calling RPC methods
^^^^^^^^^^^^^^^^^^^

As we can read in the help, our noisy sine generator ``nsg`` supports a bunch of methods, including ``get_sample()`` method.
We can retrieve that method's docstring as well:

>>> help(nsg.get_sample)

    Help on method get_sample in module qmi.core.rpc:                                                        

    get_sample(*args, **kwargs) method of qmi.core.rpc.QMI_RpcProxy instance
        rpc proxy for get_sample(self) -> float method of qmi.instruments.dummy.noisy_sine_generator.NoisySineGenerator instance.

        Get a 'sample' from the virtual instrument sine wave.

        Returns:
            sample: A time-dependent sample value of sine wave with given frequency and amplitude,           
                    and added Gaussian noise.

Now, let's give it a shot and see what happens:

>>> nsg.get_sample()

Whoops, we got an error! This is because we didn't "open" the instrument first.
Opening an instrument makes a connection to the instrument, which is potentially far away.
Closing the instrument then closes the connection again.
Now, for a virtual instrument this is of course not necessary, but as it simulates a real instrument, we also simulate opening and closing.

>>> nsg.open()
>>> nsg.get_sample()

Now we get returned a single value of the simulated NoiseSineGenerator device.

We can make a very basic graph of *nsg* samples as follows:

>>> import time
>>> for i in range(1000):
...     print(" " * int(40.0 + 0.25 * nsg.get_sample()) + "*")
...     time.sleep(0.01)

Feel free to experiment a bit with the NoisySineGenerator properties and other methods, of which you can read about by executing the ``help(nsg)``.

Also, if you want, have a look at the source code of ``qmi.instruments.dummy.noisy_sine_generator``.
This should convince you that implementing device drivers for QMI instruments is pretty straightforward.

When done, close the instrument and exit your Python interpreter:

>>> nsg.close()
>>> qmi.stop()

From now on, we will no longer tell you to execute ``qmi.stop()``, but don't forget to do it, or use a context manager.


Locking an instrument
---------------------

Because QMI allows networked access to remote instruments, there is the distinct possibility that more than one user accesses the same instrument.
This can be intentional, for example a measurement script setting the frequency of a function generator while a GUI monitors and displays that frequency.
However, it can also be unintentional, for example when a scheduled calibration routine tries to calibrate an instrument that is being used for a measurement.

To prevent unintentional simultaneous access, you can lock an instrument, preventing others from using it.
Locks are owned by the proxy, and only one proxy can own a lock at any time.

Let's see how that works.
First we create a context and the instrument:

>>> qmi.start("lock_demo")
>>> qmi.make_instrument("nsg", NoisySineGenerator)
<rpc proxy for lock_demo.nsg (qmi.instruments.dummy.noisy_sine_generator.NoisySineGenerator)>

Create two proxies to the instrument:

>>> nsg1 = qmi.get_instrument("lock_demo.nsg")
>>> nsg2 = qmi.get_instrument("lock_demo.nsg")
>>> nsg1.open()
>>> nsg2.open()

Recall that there is only one NSG instrument and only one instance of the ``NoisySineGenerator`` class.
Let's lock the instrument:

>>> nsg1.lock()
True

The return value tells us that the lock was granted, as can be verified:

>>> nsg1.is_locked()
True

Note that the second proxy will also see the instrument is locked:

>>> nsg2.is_locked()
True

The first proxy can interact with the instrument, but the second one cannot, because it does not own the lock:

>>> nsg1.get_sample()
18.026037686619105
>>> nsg2.get_sample()
2021-11-30 14:50:55.786 | ERROR    | qmi.core.rpc           | nsg locked, method request without lock token is denied
Traceback (most recent call last):
  File "<stdin>", line 1, in <module>
  File "./qmi/core/rpc.py", line 566, in <lambda>
    blocking_rpc_method_call(self._context, self._rpc_object_address, method_name, self._lock_token,
  File "./qmi/core/rpc.py", line 505, in blocking_rpc_method_call
    return future.wait(rpc_timeout)
  File "./qmi/core/rpc.py", line 458, in wait
    raise QMI_RuntimeException("The object is locked by another proxy")
qmi.core.exceptions.QMI_RuntimeException: The object is locked by another proxy

The first proxy first needs to unlock the instrument!

>>> nsg1.unlock()
True
>>> nsg1.get_sample()
98.47301719199825
>>> nsg2.get_sample()
72.86104574567875

To unlock from another proxy, within the same context, you can specify a custom lock token.

>>> nsg1.lock(lock_token="youcanunlocktoo")
True
>>> nsg2.unlock()
2021-11-30 14:53:16.091 | WARNING  | qmi.core.rpc           | Unlocking request (token=None) for nsg failed! Locked with token=QMI_LockTokenDescriptor(context_id='lock_demo', token='$lock_2').
False
>>> nsg2.unlock(lock_token="youcanunlocktoo")
True

However, if you find yourself in a situation in which the locking proxy was lost (e.g. you closed your interactive session without unlocking), or the token is unknown, there is a force unlock method.

>>> nsg2.force_unlock()
2021-11-30 14:54:47.437 | WARNING  | qmi.core.rpc           | nsg forcefully unlocked!.
>>> nsg2.is_locked()
False

It is also possible to get an instrument proxy from another context by providing that context's name as well as the instrument name.
We can then use that proxy to lock the instrument from a different context.
To show this in action, start up Python in a new terminal window and do the following:

>>> import qmi
>>> qmi.start("client")
>>> qmi.context().connect_to_peer("lock_demo")
>>> nsg3 = qmi.get_instrument("lock_demo.nsg")
>>> nsg3.unlock(context_name="lock_demo", lock_token="youcanunlocktoo")
True

Configuration
-------------
Many aspects of QMI are configurable via a *configuration file*.
The syntax of this file is very similar to `JSON <https://www.json.org/>`_,
but unlike JSON, the configuration file may contain comments starting with a ``#`` character.

You can specify the configuration file as the second argument of ``qmi.start()``.
If no ``config_file`` argument is provided to ``start`` or the argument is ``None``,
QMI will attempt to find a configuration file.
First, it will check if the ``QMI_CONFIG`` environment variable is set and, if so,
it will interpret its value as a path to the configuration file to use.
If ``QMI_CONFIG`` is not set, QMI will attempt to read the configuration from a file named ``qmi.conf`` in
the home directory (or the user folder on Windows).
If no such file exists, it will default to an empty configuration.

Let's create a configuration file with the following contents::

  {
      # Log level for messages to the console.
      "logging": {
          "console_loglevel": "INFO"
      }
  }

This configuration file changes the log level for messages that appear on the screen.
By default, QMI prints only warnings and error messages.
Our new configuration also enables printing of informational messages.
For further details about logging options, see documentation on ``qmi.core.logging_init`` module.

Test the new configuration file in a new Python session:

>>> import qmi
>>> qmi.start("hello_world")

Notice that we do not pass a ``None`` as the second argument to ``qmi.start()``.
As a result, QMI will try to read the configuration file from its default location.
If your configuration file is not in the default location, you may have to specify its location
as the second argument to ``qmi.start()``.

If the configuration file is working correctly, QMI should print a bunch of log messages
after the call to ``qmi.start()``.

We will add more settings to the configuration file as we progress through this tutorial.

Accessing a remote instrument
-----------------------------

QMI makes it easy to access an instrument instance that exists in
another Python program. The programs may even run on different computers.

The Python program that contains the instrument instance must be accessible
via the network. This can be achieved by extending the QMI configuration file.
The new file will look as follows::

  {
      # Log level for messages to the console.
      "logging": {
          "console_loglevel": "INFO"
      },

      "contexts": {
          # Testing remote instrument access.
          "instr_server": {
              "host": "127.0.0.1",
              "tcp_server_port": 40001
          }
      }
  }

Note that JSON is very picky about the use of commas.
There **must** be a comma between multiple elements in the same group,
but there **may not** be a comma after the last element of a group.

Start the instrument server in a new Python session:

>>> import qmi
>>> from qmi.instruments.dummy.noisy_sine_generator import NoisySineGenerator
>>> qmi.start("instr_server")
>>> nsg = qmi.make_instrument("nsg", NoisySineGenerator)

Because the name of the context ``instr_server`` matches the name specified in the configuration file, QMI opens a TCP server port for this context.
Other Python programs can connect to this port to access the sine generator.

To try this, leave the instrument server session running and start
another Python session in a separate terminal window:

>>> import qmi
>>> qmi.start("hello_world")
>>> qmi.context().connect_to_peer("instr_server")
>>> nsg = qmi.get_instrument("instr_server.nsg")
>>> nsg.open()
>>> nsg.get_sample()

On Windows, the peer connection probably fails and you'll have to use

>>> qmi.context().connect_to_peer("instr_server", peer_address="127.0.0.1:40001")

This example demonstrates how the second Python program is able to access
the NoisySineGenerator instance that exists within the first Python program.
To do this, the QMI context of the second program connects to the
``instr_server`` context via TCP.
Behind the scenes, the two contexts exchange messages through this connection
to arrange for the method ``get_sample()`` to be called in the first program,
and the answer to be sent to the second program.

.. note::
    **issues in connecting a "remote" context**

    Sometimes the connecting to a peer context fails. One reason is that in the ``qmi.conf`` file the IP address
    or the port number is defined wrong. One way to check the available contexts to connect to is to use command
    ``qmi.show_network_contexts()`` to list available contexts, showing their name, IP-address:port and connection
    status:

    >>> name         address         connected
    >>> ---------    --------------- ---------
    >>> instr_server 145.90.38.138:0 no
    >>> ---------    --------------- ---------

    If this doesn't match the IP:port configuration of your ``qmi.conf`` file, and you used "localhost" or "127.0.0.1" in your configuration,
    the reason is that the localhost address gets interpreted in the background as the IP address of the PC itself. But if you set something else and the
    IP addresses do not match, the connection probably fails.
    Also if the shown IP:port is not the one you defined in ``qmi.conf`` of ``instr_server``, the IP:port you gave is not in the valid range of your system.
    When this happens, ``qmi`` uses a random valid value instead.
    If only the port number does not match, it might be possible the ``qmi.conf`` configuration file was actually not read and QMI has set default (localhost) values.
    In that case, define the config file location manually in ``qmi.start`` call:

    >>> qmi.start("instr_server", config_file="<path_to_qmi.conf>")

    **Linux**

    In case you did not specify the IP:port in the ``qmi.conf`` file, you then need to specify it like this:

    >>> qmi.context().connect_to_peer("instr_server", "145.90.38.138:0")

    The IP address can also be "localhost" or "127.0.0.1" if that is used in the ``qmi.conf``.

    **Windows**

    If you try to connect to port `0` on a Windows machine, you will get an error:

    >>> OSError: [WinError 10049] The requested address is not valid in its context

    Contrary to how Linux handles this case, Windows does not allow for usage of port zero and you have to specify a non-zero port number for the context.
    On most systems, port numbers up to 1023 are reserved so it is best to use a port number > 1023.


Using the 'autoconnect' option
------------------------------

You can also use the `autoconnect` option in ``get_instrument`` to skip the step ``connect_to_peer``:

>>> import qmi
>>> qmi.start("hello_world")
>>> nsg = qmi.get_instrument("instr_server.nsg", auto_connect=True, host_port="145.90.38.138:54704")
>>> nsg.open()
>>> nsg.get_sample()
>>> -86.43253254643

One handy way of avoiding possible mistakes in defining the IP:port in ``qmi.conf`` is to use following short script:

>>> contexts = qmi.context().discover_peer_contexts()
>>> for ctx in contexts:
>>>    if ctx[0] == "instr_server":
>>>         nsg = qmi.get_instrument("instr_server.nsg", auto_connect=True, host_port=ctx[1])
>>>         break
>>>
>>> nsg.get_sample()  # will raise an exception if "instr_server" was not found in ``contexts``
>>> 60.1239025839

A simple QMI measurement script
-------------------------------

Up to this point, this tutorial has demonstrated QMI in interactive Python sessions.
For more complicated work, it is often convenient to create a dedicated Python script.

To set up a simple measurement script, create a file ``measure_demo.py`` with the following content::

    #!/usr/bin/env python

    import qmi
    from qmi.instruments.dummy.noisy_sine_generator import NoisySineGenerator

    def measure_data(nsg):
        samples = []
        for i in range(1000):
            s = nsg.get_sample()
            samples.append(s)
        print("number of samples:", len(samples))
        print("mean sample value:", sum(samples) / len(samples))

    def main():
        with qmi.start("measure_demo"):
            with qmi.make_instrument("nsg", NoisySineGenerator) as nsg:
                measure_data(nsg)

    if __name__ == "__main__":
        main()

Run the new script by typing the following command in a shell terminal::

    python measure_demo.py

Note that the script uses ``with`` statement to start and stop the QMI framework automatically.
This is just a convenient way to make sure that ``qmi.start()`` and ``qmi.stop()`` will always be called.
Similarly, the `QMI_Instrument` objects are equipped with context managers that open and close the the instrument, calling ``nsg.open()`` and ``nsg.close()`` at the creation and destruction of the instance.

.. note::
    Some users prefer to invoke scripts from an interactive Python session,
    using tricks based on ``execfile`` or ``reload`` commands.
    We do not recommend this.
    Running multiple scripts (or versions) in the same Python session
    causes the scripts to affect each other in ways that are difficult to predict,
    and produces errors that are hard to track down.
    To avoid this, simply run each script in a separate Python process from the shell command line.

Making a QMI task
-----------------

In some cases, it may be necessary to perform measurements while
simultaneously running a continuous background task.
A good example could be a control loop, which measures a signal and
performs a corresponding adjustment of some parameter at a regular interval.

A *QMI Task* is a procedure which runs independently and continuously
in the background inside a Python program.
The same program can perform different activities in its main control
flow while the task continues to run in a separate background thread.

Creating a custom task involves creating a Python class which derives
from :py:class:`qmi.core.task.QMI_Task`.
While it is possible to define tasks in the top-level script file,
we recommend creating a separate Python module for each of them instead.
The reason for this is reusability: if you define your task in a separate module,
it can not just be invoked through your script, but also through other tools,
such as ``qmi_proc``, which we will cover later on.

To demonstrate a custom task, create a new Python module inside
the module path for your project. If you don't have a module path
yet, just create a file ``demo_task.py`` in the current directory::

    import qmi
    from qmi.core.task import QMI_Task

    class DemoTask(QMI_Task):

        def run(self):
            print("starting the background task")
            nsg = qmi.get_instrument("task_demo.nsg")
            while True:
                sample = nsg.get_sample()
                amplitude = nsg.get_amplitude()
                if abs(sample) > 10:
                    amplitude *= 0.9
                else:
                    amplitude *= 1.1
                nsg.set_amplitude(amplitude)
                self.sleep(0.1)

Note that we define a custom class ``DemoTask`` with one special method named ``run()``.
This method contains the code that makes up the background task.
In this simple example, the task simply loops 10 times per second, reading a sample
from the sine generator and adjusting its amplitude.
The task uses the function :py:func:`qmi.core.task.QMI_Task.sleep` to sleep instead
of ``time.sleep()``. The advantage of ``QMI_Task.sleep()`` is that it stops waiting
immediately when it is necessary to stop the task.

Finally, create a top-level script ``task_demo.py`` which starts
the task and continues to perform other activities::

    #!/usr/bin/env python

    import time
    import qmi
    from qmi.instruments.dummy.noisy_sine_generator import NoisySineGenerator
    from demo_task import DemoTask

    def main():
        with qmi.start("task_demo"):
            with qmi.make_instrument("nsg", NoisySineGenerator) as nsg:
                task = qmi.make_task("task", DemoTask)
                task.start()
                print("the task has been started")
                time.sleep(1)
                for i in range(5):
                    print("amplitude =", nsg.get_amplitude())
                    time.sleep(1)
                task.stop()
                task.join()
                print("the task has been stopped")

    if __name__ == "__main__":
        main()

Note that the main script creates an instance of the ``NoisySineGenerator``
just like in previous demos.
This instance of the sine generator will also be used by the background task.
Next, the script uses :py:func:`qmi.make_task() <qmi.core.context_singleton.make_task>`
to create an instance of ``DemoTask``.
After creating the task, it needs to be started by calling the method
:py:func:`task.start() <qmi.core.task.QMI_TaskRunner.start>`.
From that point on, the task runs in the background while the main script
keeps its hands free to do other things.
In this example, it just reads the amplitude of the sine generator
a couple of times.
Eventually, the main script calls the methods :py:func:`task.stop() <qmi.core.task.QMI_TaskRunner.stop>`
to tell the task to stop, followed by :py:func:`task.join() <qmi.core.task.QMI_TaskRunner.join>`
to wait until the task is fully stopped.

Run the script from the shell command line::

    python task_demo.py

The script prints a warning when the task stops.
This happens because stopping the task raises
:py:class:`QMI_TaskStopException <qmi.core.exceptions.QMI_TaskStopException>`
in response to the call ``task.stop()``.
The warning looks rather impressive since it also dumps a stack trace,
but it is quite harmless.

Using the QMI_LoopTask to make a task
-------------------------------------

In the above example we could instead of "regular" task, create a **QMI_LoopTask** instance::

    from qmi.core.task import QMI_LoopTask
    ...

    class DemoLoopTask(QMI_LoopTask):
        def loop_prepare(self):
            # get the instrument
            self.nsg = qmi.get_instrument("task_demo.nsg")

        def loop_iteration(self):
            # Define the period actions
            sample = self.nsg.get_sample()
            amplitude = self.nsg.get_amplitude()
            if abs(sample) > 10:
                amplitude *= 0.9
            else:
                amplitude *= 1.1
            self.nsg.set_amplitude(amplitude)

The **QMI_LoopTask subclass** ``__init__()`` takes additional parameters `loop_period` and `policy`. These additional parameters
can be passed to `context.make_task()`. In the ``task_demo.py`` edit the ``make_task`` call to be::

    from qmi.core.task import QMI_LoopTaskMissedLoopPolicy
    from demo_task import DemoLoopTask
    ...
                task = qmi.make_task("task", DemoLoopTask, loop_period=1E-6, policy=QMI_LoopTaskMissedLoopPolicy.SKIP)
                task.start()
                print("the task has been started")
                time.sleep(1E-5)
                for i in range(5):
                    print("amplitude =", nsg.get_amplitude())
                    time.sleep(1E-5)
                task.stop()
                task.join()
                print("the task has been stopped")

Now, the task runs at loop period of 1 us, and if executing the ``loop_iteration`` function takes longer than the ``loop_period``,
it just skips to the next scheduled period as it uses policy ``SKIP``.
This is probably useful in cases where we can only collect data at specific moments in time, but due to the high frequency of the loop period we might miss the next period.
Other options for policies are the default of ``IMMEDIATE``, which tries to execute the following period as soon as possible, or ``TERMINATE`` which stops the loop if a period is overdue.

**Context management**
======================

QMI offers a few context managers to facilitate better control of the QMI contexts, instruments, tasks and signals.

QMI contexts can be started and stopped automatically, through use of the ``with`` statement::

    with qmi.start("name"):
        custom_code_here ...

This has the same effect as::

    qmi.start("name")
    try:
        custom_code_here ...
    finally:
        qmi.stop()

both ensuring that ``qmi.stop()`` will be called even when an error occurs in the custom code.

We can make instruments and tasks in the QMI context. For automatic opening and closing of an instrument driver instance
based on `QMI_Instrument`, we can do::

    with qmi.make_instrument("instrument_name", InstrumentClass, ...) as instr:
        custom_code_here...

which has the same effect as::

    instr = qmi.make_instrument("instrument_name", InstrumentClass)
    instr.open()
    try:
        custom_code_here...
    finally:
        instr.close()

For tasks we can use the context management protocol to automatically start the task thread when entering a task's `QMI_LoopTask` context,
and stopping and joining to it at exit. Similar to the instrument, we can do::

    with qmi.make_task("task_name", TaskClass, ...) as task:
         task_code_here...

``qmi.utils.context_managers`` also provides a few generic context managers, `start_stop`, `open_close`, `lock_unlock` and
`subscribe_unsubscribe`, meant for objects that are not context managers themselves. For contexts, tasks and instruments as
shown above, prefer their own context manager instead.

The `start_stop` context manager is meant for objects with `start()`/`stop()` methods, such as an instrument with an
acquisition or output start/stop, or an ADwin process (`qmi.utils.adwin_manager.AdwinProcess`). Typical use::

    with start_stop(awg):
        custom_code_here...

which has the same effect as::

    awg.start()
    try:
        custom_code_here...
    finally:
        awg.stop()

Similarly, `open_close` is meant for objects with `open()`/`close()` methods, such as a transport (`QMI_UdpTransport`,
`QMI_TcpTransport`). Typical use::

    with open_close(transport):
        custom_code_here...

The `lock_unlock` manager is meant for RPC objects that the user wants to lock while they are used by some script or task.
Typical use::

    some_instr = qmi.get_instrument(...)
    with lock_unlock(some_instr):
        privileged_code_here...

The `lock_unlock` context manager accepts also extra input arguments, so that `timeout` and `lock_token` arguments can
also be given for the context manager.

And the final `subscribe_unsubscribe` context manager is meant to be used with signals. For example, a task has signal
named `sig_send_data` in the task's class. And we want to subscribe to it to receive data updates. If a task is f.ex.
obtained from another context, and we want to receive in `data_receiver`::

    signal_task = qmi.get_task(...)
    data_receiver = QMI_SignalReceiver()
    with subscribe_unsubscribe(signal_task.sig_send_data, data_receiver):
        data = data_receiver.get_next_signal()

If the task is 'running' and publishing data, the receiver should receive the data from it and then unsubscribe from
the signal again. Forgetting to unsubscribe from the signal could possibly lead to memory issues if the receiver is
still present, because then the published data could keep accumulating into the receiver queue.

See `Publishing and receiving signals`_ for more about signals and this context manager.

Tasks and RPC methods
---------------------

Tasks cannot have RPC methods in them by design.
Nevertheless, in some special cases the user might like to monitor and control
a value or values at some unknown moment while the task is running.
Say for example, that we would like to retrieve and control the ``amplitude`` value of our ``DemoTask``.
To do this, first we need to make an attribute for the object by introducing it in ``__init__``::

   def __init__(self, task_runner, name, amplitude_factor=1.0):
        super().__init__(task_runner, name)
        self.amplitude_factor = amplitude_factor
        ...
        # and we can modify in the while-loop 'amplitude' with 'self.amplitude_factor'
        ...
                nsg.set_amplitude(amplitude * self.amplitude_factor)

Now, the amplitude value is accessible on the thread, but we still need to customize the task runner to control it.
Try making the following class::

    class CustomTaskRunner(QMI_TaskRunner):
        @rpc_method
        def set_amplitude_factor(self, amplitude: float):
            if hasattr(self._thread.task, "amplitude_factor"):
                self._thread.task.amplitude_factor = amplitude

            else:
                raise qmi.core.exceptions.QMI_TaskRunException("No such attribute in task: 'amplitude_factor'")

And give it as the ``task_runner`` input when making the task, it is possible to change the value from outside the task.
We now also switch to use the internal context manager for tasks::

    ...
                with qmi.make_task("task", DemoTask, task_runner=CustomTaskRunner) as task:
                    print("the task has been started")
                    time.sleep(1)
                    task.set_amplitude_factor(1.0)
                    for i in range(5):
                        print("amplitude =", nsg.get_amplitude())
                        time.sleep(1)
                        # modify amplitude with factor

                   print("the task has been stopped")

With factor 1.0 we get our expected output:

>>> amplitude = 47.35139310000002
>>> amplitude = 24.663698713618015
>>> amplitude = 14.27385047108156
>>> amplitude = 12.340263428871816
>>> amplitude = 15.93705494741007

But by changing the factor to e.g. 0.9 we drift quickly to lower values:

>>> amplitude = 47.351393100000024
>>> amplitude = 27.404109681797806
>>> amplitude = 9.178708335524494
>>> amplitude = 8.384908374123494
>>> amplitude = 6.204404318848784

Or setting it to 1.1 we bounce back to large values:

>>> amplitude = 47.35139310000001
>>> amplitude = 30.14452064997758
>>> amplitude = 41.13632448440297
>>> amplitude = 56.13614532919599
>>> amplitude = 62.677189624461896

Let's build up the task and control in another way, making use of another custom task runner. In this example, we build the control
of the task in the script instead of inside the task. We now rewrite the script ``task_demo.py`` to be::

    #!/usr/bin/env python

    import time
    import qmi
    from qmi.instruments.dummy.noisy_sine_generator import NoisySineGenerator
    from demo_task import DemoTask

    class CustomRpcControlTaskRunner(QMI_TaskRunner):
        @rpc_method
        def set_amplitude(self, amplitude: float):
            settings = self.get_settings()
            settings.amplitude = amplitude
            self.set_settings(settings)

    def main_2():
        with qmi.start("task_demo"):
            with qmi.make_instrument("nsg", NoisySineGenerator) as nsg:
                with qmi.make_task("task", DemoRpcControlTask, task_runner=CustomRpcControlTaskRunner) as task:
                    print("the task has been started")
                    for i in range(5):
                        sample = nsg.get_sample()
                        amplitude = nsg.get_amplitude()
                        print("sample =", sample, "amplitude =", amplitude)
                        if abs(sample) > 10:
                            task.set_amplitude(amplitude * 0.9)
                        else:
                            task.set_amplitude(amplitude * 1.1)
                        time.sleep(1)

                print("the task has been stopped")


    if __name__ == "__main__":
        main_2()

You can see now that the control of the amplitude is now done in this script instead of the task. For that we use the ``get_settings`` and ``set_settings``
methods of the **QMI_TaskRunner** class. We rewrite the file ``demo_task.py`` to make use of the ``self.settings`` attribute and ``update_settings`` method of **QMI_Task** class::

    from dataclasses import dataclass
    import qmi
    from qmi.core.task import QMI_Task
    from qmi.core.task import QMI_LoopTask


    @dataclass
    class DemoLoopTaskSettings:
        sample: float
        amplitude: float


    class DemoRpcControlTask(QMI_Task):

        def __init__(self, task_runner, name):
            super().__init__(task_runner, name)
            self.settings = DemoLoopTaskSettings(amplitude=100.0, sample=None)

        def run(self):
            print("starting the background task")
            nsg = qmi.get_instrument("task_demo.nsg")
            while not self.stop_requested():
                self.update_settings()
                nsg.set_amplitude(self.settings.amplitude)
                self.sleep(1.0)

Here, the initialization of the ``self.settings`` is done in the ``__init__`` of the task. The ``amplitude`` requires now
a valid value for start, ``sample`` can be initialized as ``None`` as it is calculated from ``amplitude`` in the instrument.
The task now checks the latest settings and uses the ``amplitude`` value of the settings to set new amplitude in the instrument.
The manipulation of the ``amplitude`` goes through the ``self.settings``, where the settings is manipulated by the custom task runner
class' ``CustomRpcControlTaskRunner.set_amplitude`` RPC method.

An example output is:

>>> sample = 8.592947545820666 amplitude = 100.0
>>> sample = 24.585371581587616 amplitude = 110.00000000000001
>>> sample = 28.763647335054355 amplitude = 99.00000000000001
>>> sample = 33.873943823248275 amplitude = 89.10000000000001
>>> sample = 39.12230323820781 amplitude = 80.19000000000001

Publishing and receiving signals
---------------------------------

So far, all communication went one way: a script calls an RPC method and waits for the answer.
Often a task or instrument *produces* data at its own pace, e.g. a wavemeter reading out frequencies
or a monitor task that detects a fault. Instead of polling such objects, other tasks and scripts can
*subscribe* to the *signals* that the object *publishes*.

A signal is declared as a class attribute with :py:class:`QMI_Signal <qmi.core.pubsub.QMI_Signal>`,
listing the types of the arguments that are published with it. A signal without arguments works as a
simple trigger. Any `QMI_RpcObject` can publish signals, so this works for tasks, instruments and plain
RPC objects alike. The complete, runnable code of this section is in the ``examples/signals`` directory of the
QMI repository.

Create a module ``demo_signals.py`` with a task that samples our ``NoisySineGenerator`` and publishes every
sample, plus a trigger when the sample is out of range::

    import time
    from typing import NamedTuple

    import qmi
    from qmi.core.exceptions import QMI_TaskStopException
    from qmi.core.pubsub import QMI_Signal
    from qmi.core.task import QMI_Task


    class SampleData(NamedTuple):
        timestamp: float
        value: float


    class SamplerTask(QMI_Task):

        sig_sample = QMI_Signal([SampleData])  # Data signal with one argument.
        sig_overrange = QMI_Signal([])         # Trigger signal without arguments.

        def __init__(self, task_runner, name, nsg_name, rate=10.0, threshold=50.0):
            super().__init__(task_runner, name)
            self._nsg_name = nsg_name
            self._period = 1.0 / rate
            self._threshold = threshold

        def run(self):
            nsg = qmi.get_instrument(self._nsg_name)
            try:
                while not self.stop_requested():
                    sample = SampleData(timestamp=time.time(), value=nsg.get_sample())
                    self.sig_sample.publish(sample)
                    if abs(sample.value) > self._threshold:
                        self.sig_overrange.publish()

                    self.sleep(self._period)

            except QMI_TaskStopException:
                pass  # A normal stop request.

Inside the task, ``self.sig_sample`` has a ``publish()`` method. Every call broadcasts the arguments to all
receivers that are subscribed at that moment, in this program or in any connected program.

.. note::
    Signal arguments are pickled when they travel to another context. Use simple, picklable types and
    define custom types such as ``SampleData`` at module level, in a module that the subscribers can import
    as well. A ``NamedTuple`` or a ``dataclass`` works well.

Receiving signals
^^^^^^^^^^^^^^^^^

On the receiving side, the proxy of the task offers the same signal attributes, now as
:py:class:`QMI_SignalSubscriber <qmi.core.pubsub.QMI_SignalSubscriber>` objects. To receive signals,
create a :py:class:`QMI_SignalReceiver <qmi.core.pubsub.QMI_SignalReceiver>`, which is a queue,
and subscribe it::

    receiver = QMI_SignalReceiver()
    sampler.sig_sample.subscribe(receiver)
    try:
        for _ in range(3):
            received = receiver.get_next_signal(timeout=1.0)
            sample = received.args[0]
            print(f"{received.publisher_name}.{received.signal_name}: value = {sample.value:.2f}")
    finally:
        sampler.sig_sample.unsubscribe(receiver)

:py:meth:`get_next_signal() <qmi.core.pubsub.QMI_SignalReceiver.get_next_signal>` returns the oldest signal in
the queue as a :py:class:`ReceivedSignal <qmi.core.pubsub.ReceivedSignal>` tuple, which contains the publishing
context and object, the signal name, the arguments in ``args`` and a sequence number. If the queue is empty, it
waits at most ``timeout`` seconds and then raises ``QMI_TimeoutException``. Note that the default timeout is ``0``,
i.e. no waiting at all, and ``timeout=None`` waits forever.

The ``finally`` clause is important: a receiver that is not unsubscribed keeps queueing signals for as long as the
program runs. The :py:func:`subscribe_unsubscribe <qmi.utils.context_managers.subscribe_unsubscribe>` context
manager does the bookkeeping for you. If you pass ``None`` as the receiver, it creates one with default settings::

    from qmi.utils.context_managers import subscribe_unsubscribe

    with subscribe_unsubscribe(sampler.sig_sample, None) as receiver:
        for _ in range(3):
            sample = receiver.get_next_signal(timeout=1.0).args[0]
            print(f"value = {sample.value:.2f}")

Waiting for a trigger works the same way; the received ``args`` is just an empty tuple::

    with subscribe_unsubscribe(sampler.sig_overrange, None) as trigger:
        nsg.set_amplitude(200.0)  # Provoke the trigger.
        try:
            trigger.get_next_signal(timeout=5.0)
            print("over-range!")
        except QMI_TimeoutException:
            print("no over-range within 5 seconds")

A receiver is only subscribed *after* the ``subscribe()`` call, so it never sees signals published earlier.
To be sure that you only process fresh data in a receiver that has been subscribed for a while, call
``receiver.discard_all()`` before you start waiting.

The receive queue
^^^^^^^^^^^^^^^^^

By default a receiver keeps up to 10000 signals and drops the *oldest* signal when the queue is full.
Both can be changed. For a control loop that only cares about the *latest* value, a queue length of one is
the natural choice::

    receiver = QMI_SignalReceiver(max_queue_length=1, discard_policy=QMI_SignalReceiver.DISCARD_OLD)

With ``discard_policy=QMI_SignalReceiver.DISCARD_NEW`` the receiver keeps the first signals and ignores new ones
while the queue is full. The ``receiver_seqnr`` field counts every signal the receiver was offered, so a gap in
the sequence numbers shows that signals were dropped::

    receiver = QMI_SignalReceiver(max_queue_length=3)
    with subscribe_unsubscribe(sampler.sig_sample, receiver):
        time.sleep(1.0)  # About 10 samples are published; only the last 3 are kept.
        seqnrs = [receiver.get_next_signal().receiver_seqnr for _ in range(receiver.get_queue_length())]
        print(seqnrs)  # For example [6, 7, 8].

Signals between tasks
^^^^^^^^^^^^^^^^^^^^^

Signals are a good way to chain tasks without the tasks knowing about each other. Let us turn the amplitude
control loop of the ``DemoTask`` into a task that is driven by the samples of the ``SamplerTask``. The signal to
listen to is passed as a constructor argument, and the task publishes a signal of its own::

    from qmi.core.exceptions import QMI_TaskStopException, QMI_TimeoutException
    from qmi.core.pubsub import QMI_Signal, QMI_SignalReceiver, QMI_SignalSubscriber
    from qmi.utils.context_managers import subscribe_unsubscribe


    class AmplitudeControlSettings(NamedTuple):
        limit: float
        gain: float


    class AmplitudeControlTask(QMI_Task):

        sig_amplitude_changed = QMI_Signal([float])

        def __init__(self, task_runner, name, nsg_name, sample_signal: QMI_SignalSubscriber):
            super().__init__(task_runner, name)
            self._nsg_name = nsg_name
            self._sample_signal = sample_signal
            self.settings = AmplitudeControlSettings(limit=10.0, gain=0.1)

        def run(self):
            nsg = qmi.get_instrument(self._nsg_name)
            receiver = QMI_SignalReceiver(max_queue_length=1, discard_policy=QMI_SignalReceiver.DISCARD_OLD)
            with subscribe_unsubscribe(self._sample_signal, receiver):
                try:
                    while not self.stop_requested():
                        self.update_settings()
                        try:
                            received = receiver.get_next_signal(timeout=1.0)
                        except QMI_TimeoutException:
                            continue  # The publisher is not running (yet).

                        sample = received.args[0]
                        amplitude = nsg.get_amplitude()
                        if abs(sample.value) > self.settings.limit:
                            amplitude *= 1.0 - self.settings.gain
                        else:
                            amplitude *= 1.0 + self.settings.gain

                        nsg.set_amplitude(amplitude)
                        self.sig_amplitude_changed.publish(amplitude)

                except QMI_TaskStopException:
                    pass

Note that the task does not need ``self.sleep()``: the loop is paced by the incoming samples. When
``get_next_signal()`` is called from a task thread, a stop request interrupts the wait and raises
``QMI_TaskStopException``, just like ``self.sleep()`` does. The context manager then unsubscribes the receiver.

The task is created with the signal of the sampler proxy as an argument::

    with qmi.make_task("sampler", SamplerTask, "signal_demo.nsg") as sampler:
        with qmi.make_task("control", AmplitudeControlTask, "signal_demo.nsg", sampler.sig_sample) as control:
            ...

Every ``QMI_Task`` also has a built-in signal ``sig_settings_updated``, which ``update_settings()`` publishes
with the new settings. Subscribe to it when you need to know that another client changed the settings of a task.
Similarly, a ``QMI_LoopTask`` publishes ``sig_status_updated`` when its status changes.

Signals from RPC objects
^^^^^^^^^^^^^^^^^^^^^^^^

Publishing is not limited to tasks. Here, a simulated shutter announces every state change made through its
RPC methods::

    from qmi.core.rpc import QMI_RpcObject, rpc_method


    class Shutter(QMI_RpcObject):

        sig_state = QMI_Signal([bool])

        def __init__(self, context, name):
            super().__init__(context, name)
            self._is_open = False

        def _set_state(self, is_open):
            self._is_open = is_open
            self.sig_state.publish(is_open)

        @rpc_method
        def open(self):
            self._set_state(True)

        @rpc_method
        def close(self):
            self._set_state(False)

One receiver can be subscribed to several signals, even from different publishers. The ``signal_name`` (and
``publisher_name``) of the received signal tell them apart. ``contextlib.ExitStack`` combines several
``subscribe_unsubscribe`` context managers::

    from contextlib import ExitStack

    shutter = qmi.make_rpc_object("shutter", Shutter)
    receiver = QMI_SignalReceiver()
    with ExitStack() as stack:
        for signal in (control.sig_amplitude_changed, control.sig_settings_updated, shutter.sig_state):
            stack.enter_context(subscribe_unsubscribe(signal, receiver))

        shutter.open()
        control.set_settings(AmplitudeControlSettings(limit=20.0, gain=0.05))
        time.sleep(0.5)
        shutter.close()

        while receiver.has_signal_ready():
            received = receiver.get_next_signal()
            if received.signal_name == "sig_state":
                print("shutter is", "open" if received.args[0] else "closed")
            elif received.signal_name == "sig_settings_updated":
                print("controller has new settings:", received.args[0])
            else:
                print(f"amplitude = {received.args[0]:.2f}")

An example output is:

>>> shutter is open
>>> amplitude = 180.00
>>> controller has new settings: AmplitudeControlSettings(limit=20.0, gain=0.05)
>>> amplitude = 171.00
>>> amplitude = 162.45
>>> amplitude = 154.33
>>> shutter is closed

Each signal needs its own ``subscribe()``/``unsubscribe()`` pair, and subscribing the same receiver twice to the
same signal is an error. When subscribing in a loop, make sure that every signal is later unsubscribed with the
same receiver it was subscribed with; the ``ExitStack`` takes care of that.

Receiving signals from another program
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Signals cross context boundaries in exactly the same way as RPC calls. Run the sampler in a program whose context
has a TCP server port in ``qmi.conf`` (see `Accessing a remote instrument`_), e.g. ``signal_server.py``::

    with qmi.start("signal_server"):
        with qmi.make_instrument("nsg", NoisySineGenerator):
            with qmi.make_task("sampler", SamplerTask, "signal_server.nsg"):
                try:
                    while True:
                        time.sleep(1.0)
                except KeyboardInterrupt:
                    pass

In another program, get a proxy of the remote task and subscribe as before::

    with qmi.start("signal_client"):
        sampler = qmi.get_task("signal_server.sampler", auto_connect=True, host_port="127.0.0.1:40002")
        with subscribe_unsubscribe(sampler.sig_sample, None) as receiver:
            for _ in range(5):
                received = receiver.get_next_signal(timeout=2.0)
                print(f"{received.publisher_context}.{received.publisher_name}: {received.args[0].value:.2f}")

>>> signal_server.sampler: 98.26
>>> signal_server.sampler: 22.55
>>> signal_server.sampler: -86.27

The client must be able to import ``demo_signals`` to unpickle the ``SampleData`` arguments.

Managing background processes
-----------------------------

A complex system often requires that several tasks are performed continuously.
It may be convenient to split these tasks up into separate Python programs.
This is not required; QMI makes it possible and easy to run multiple *tasks*
in a single Python program with the method demonstrated in the previous section.
However, running the tasks in separate programs can add flexibility and
also makes it possible to run some of the programs on separate computers.

After splitting up your project into many separate Python programs,
how do you start them all up in the morning and keep track of which
programs are running? That is where ``qmi_proc`` comes to the rescue.

``qmi_proc`` is a command-line tool to start and stop QMI processes
(by process, we simply mean a running program).
It can even manage programs on different computers via SSH.

``qmi_proc`` demo
=================

To demonstrate the use of ``qmi_proc``, let's create a QMI program
that keeps running, doing some thing, until explicitly told to stop.
A real background program would likely create instruments or tasks,
but our example program will just print messages.
For the program to be manageable by ``qmi_proc``, it must be implemented
as a Python module inside the module path of the project.
If you don't have a module path yet, just create a file ``proc_demo.py``
in the current directory::

    import time
    import qmi

    def main():
        with qmi.start("proc_demo"):
            print("just started the background process")
            while not qmi.context().shutdown_requested():
                print("process is still running")
                time.sleep(1)
            print("process now stopping")

    if __name__ == "__main__":
        main()

Let's test that this program works when started manually
from the shell command-line::

    python -m proc_demo

Note the ``-m`` flag which tells the Python interpreter to load
this program as a module.
The program should start and keep printing messages.
Press ``Ctrl-C`` to stop it when you are ready to move on.

The next step is to change the QMI configuration file to set up
this program as a background process.
In the configuration data below, set the value of ``program_module``
to the fully qualified module path of the Python module that implements
the program (this is the same as the name following the ``-m`` flag above)::

  {
      # Log level for messages to the console.
      "logging": {
          "console_loglevel": "INFO"
      },

      "contexts": {
          # Testing remote instrument access.
          "instr_server": {
              "host": "127.0.0.1",
              "tcp_server_port": 40001
          },

          # Testing process management.
          "proc_demo": {
              "host": "127.0.0.1",
              "tcp_server_port": 40002,
              "enabled": true,
              "program_module": "proc_demo"
          }
      }
  }

Now we can manage the example program through ``qmi_proc``.
If your ``$PATH`` variable is set up correctly for QMI, you can
run the tool simply by typing ``qmi_proc`` at the shell command-line::

  qmi_proc status

Alternatively, you can run ``qmi_proc`` as a Python module::

  python -m qmi.tools.proc status

You should see a list of configured processes.
In this case the list contains just one process called ``proc_demo``
and should be reported as ``OFFLINE``.
Now let's start the background process by running::

  qmi_proc start proc_demo

This should set the process status to ``STARTED``.
The program will remain running in the background, with its output messages
redirected to a file ``proc_demo_<date>_<time>.out`` in the home directory.
Run ``qmi_proc status`` again to check that the program is still running.
After a while, run ``qmi_proc stop proc_demo`` to stop the background process.

Further options
===============

The ``qmi_proc`` provides also other options to facilitate starting and stopping processes. Beyond ``start`` and ``stop`` there are:
  - The ``restart`` option that simply calls first ``stop`` and then ``start``.
  - Together with ``start``, ``stop`` or ``restart`` you can also add arguments:

    * ``--all`` to (re)start/stop all configured contexts in the QMI configuration file.
    * ``--locals`` to (re)start/stop all configured LOCAL contexts.
    * ``--config <path_to_config_file>`` to specify the configuration file to be used.

Note that the ``--all`` and ``--locals`` options will work only for context in the configuration file that have
  - ``"enabled": true`` and
  - ``"program_module": "your.program.module"`` defined.

Also, you cannot start or stop processes that are not configured in the configuration file.
It is also possible to run the ``qmi_proc`` interactively in a ``server`` mode. Start it with::

  qmi_proc server <--config path/to/your.conf>

Then in the interactive mode type e.g.::

  START proc_demo

and then after it should be stopped::

  STOP proc_demo

At the moment no further commands are enabled and any other command exits the server.
This functionality might get deprecated in the future.
