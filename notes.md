# **Known issues**
- [x] Cannot run by double-clicking python file, have to run from CLI
  - Run by double-clicking the .bat file.
- [x] Fixing output report default column width
  - Added function to manually select column widths.


## **Data we cannot get from report**
- donor number
- classification (UA, MHC, etc.)
    - we will get this eventually when we update ASpace
- archival object ids


# **Comments**
- [x] visibility to subect fields
  - Can be sorted using the Auto-filter dropdown and searching with text.
- [x] output to Excel spreadsheet
- is the number of subjects the right way to go about prioritizing?
  - Assigning particular weights to specific subjects?
  - More flexibility, after all it's not supposed to be prescriptive
- [x] Location
- [x] Base time in backlog on the earliest acquisition
  - grouped accessions by donor, prioritized by highest ranked individual accession
- [x] Incorporate legacy data, but prefer new subjects if available
  - Counts legacy data as subject score. 1 point if data in identity score, UA collecting area, and MHC collecting area.
  - Michelle wants to have data about USE, indicating collections that should be processed with anticipated high use bc of data about other

## **Ideas for subjects**
- Take directly from BHL collecting priorities
  1. U-M History
  2. Politics and public policy
  3. Underdocumented communities
  4. Environment/climate history
  5. Arts, music, culture
- Keeps it very simple with broad, non-overlapping scopes
- Good practical application for the *new* collecting policy!!!
- Thinking about weighting subjects so that certain ones (U-M history) impact scores less

- Carolyn mentioned wanting a way to indicate IHP collections...
  - Could add that as an additional subject heading
  - Could add a BHL classification to indicate, but can't access that in the data until we update.
  - What does Carolyn look at when evaluating IHP collections?
  - IHP subject might not be 

## **Re: implementation of legacy data**
- currently, only adds 1 to subject score if ANY 'identity descriptors'
- should add same number of points as # id descriptors?





