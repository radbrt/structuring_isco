# The task-centered job analysis framework

This repo is a framework that helps researchers analyze jobs, as thought of as a collection of tasks. There are some basic primitive assumptions that undergird the entire approach:

- A job is a combination of tasks (we know this is a simplification, and we accept it)
- If two jobs consist of the same tasks, they are, essentially, the same job
- There are a large number of research questions that can be answered by analyzing jobs and skills as a network
- Deriving additional information/properties to augment the graph (nodes), will add value to the analysis

The focus of this project is:
- Maintaining a graph of jobs and tasks
- Creating a way to add a new property to nodes in a graph by posing a question, apply it to all nodes of a particular type (tasks or jobs), receive an answer (typically categorical or a number), and add the answer to the nodes.
- Allowing researchers to do exploratory data analysis on the graph as it is gradually refined and enriched.